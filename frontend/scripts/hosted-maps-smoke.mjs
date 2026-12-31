import { chromium } from "@playwright/test";
import { verifyDestinationPhotos } from "./destination-photo-contract.mjs";

function argument(name) {
  const prefix = `--${name}=`;
  return process.argv.find((entry) => entry.startsWith(prefix))?.slice(prefix.length) || "";
}

const baseUrl = argument("url").replace(/\/$/, "");
const environment = argument("environment");
// Accepts only Google's "billing is not enabled" error. Every other check still has to pass.
const allowMapsBillingError = process.argv.includes("--allow-maps-billing-error");
if (!baseUrl) {
  console.error("ERROR: --url=<hosted app URL> is required");
  process.exit(2);
}
if (!["canary", "production"].includes(environment)) {
  console.error("ERROR: --environment=<canary|production> is required");
  process.exit(2);
}

async function launchBrowser() {
  try {
    return await chromium.launch({ channel: "chrome" });
  } catch {
    return chromium.launch();
  }
}

const browser = await launchBrowser();
const context = await browser.newContext();
const page = await context.newPage();
const browserErrors = [];
page.on("console", (message) => {
  if (message.type() === "error") browserErrors.push(message.text());
});
page.on("pageerror", (error) => browserErrors.push(String(error)));

try {
  await page.goto(baseUrl, { waitUntil: "domcontentloaded", timeout: 45000 });
  const mapResult = await page.evaluate(async () => {
    const configResponse = await fetch("/api/maps/config");
    const config = await configResponse.json();
    if (!config.enabled || !config.key) return { loaded: false, reason: "Maps disabled" };

    return new Promise((resolve) => {
      const timeout = window.setTimeout(
        () => resolve({ loaded: false, reason: "Maps callback timed out" }),
        15000,
      );
      window.gm_authFailure = () => {
        window.__tripplannerMapsAuthFailed = true;
        window.clearTimeout(timeout);
        resolve({ loaded: false, reason: "Google rejected the browser key or referrer" });
      };
      window.__tripplannerSmoke = () => {
        window.clearTimeout(timeout);
        resolve({ loaded: Boolean(window.google?.maps), reason: "Maps callback completed" });
      };
      const script = document.createElement("script");
      script.src = `https://maps.googleapis.com/maps/api/js?key=${encodeURIComponent(config.key)}&callback=__tripplannerSmoke`;
      script.onerror = () => {
        window.clearTimeout(timeout);
        resolve({ loaded: false, reason: "Maps script failed to load" });
      };
      document.head.appendChild(script);
    });
  });
  if (!mapResult.loaded) throw new Error(mapResult.reason);
  await page.evaluate(() => {
    const container = document.createElement("div");
    container.style.cssText = "width:320px;height:240px";
    document.body.appendChild(container);
    window.__tripplannerSmokeMap = new window.google.maps.Map(container, {
      center: { lat: 48.8566, lng: 2.3522 },
      zoom: 10,
    });
  });
  await page.waitForTimeout(2500);
  const authFailed = await page.evaluate(() => Boolean(window.__tripplannerMapsAuthFailed));
  const mapsErrors = browserErrors.filter((line) => /Google Maps JavaScript API error/.test(line));
  const onlyBillingErrors = mapsErrors.length > 0
    && mapsErrors.every((line) => /BillingNotEnabledMapError/.test(line));
  const billingErrorAccepted = allowMapsBillingError && onlyBillingErrors;
  if (authFailed && !billingErrorAccepted) throw new Error("Google rejected the browser key or referrer");
  const unexpectedErrors = browserErrors.filter((line) => !billingErrorAccepted || !mapsErrors.includes(line));
  if (unexpectedErrors.some((line) => /Google Maps JavaScript API error|UrlAuthenticationCommonError/.test(line))) {
    throw new Error(browserErrors.join(" | "));
  }
  console.log(billingErrorAccepted
    ? `[KNOWN FAILURE] Google Maps billing is not enabled for ${baseUrl}; accepted by --allow-maps-billing-error`
    : `[PASS] Maps JavaScript authorized for ${baseUrl}`);

  const smokeUser = "web-00000000-0000-4000-8000-000000000030";
  const guestResponse = await context.request.post(`${baseUrl}/api/auth/guest/session`, {
    data: { user_id: smokeUser },
  });
  if (!guestResponse.ok()) throw new Error(`guest session HTTP ${guestResponse.status()}`);
  const guestToken = (await guestResponse.json()).token;
  if (!guestToken) throw new Error("guest session token missing");
  const overviewResponse = await context.request.get(
    `${baseUrl}/api/destination/overview?destination=Paris&news=false&user_id=${encodeURIComponent(smokeUser)}`,
    { headers: { Authorization: `Bearer ${guestToken}` } },
  );
  if (!overviewResponse.ok()) throw new Error(`destination overview HTTP ${overviewResponse.status()}`);
  const overview = await overviewResponse.json();
  const photoCount = verifyDestinationPhotos(overview, environment);
  if (!photoCount) {
    console.log("[SKIP] Destination photo contract (no cached photos available in canary)");
  } else {
    console.log(`[PASS] Destination photo contract (${photoCount} valid HTTPS Google photo URLs; CDN expiry is not a release gate)`);
  }
} finally {
  await browser.close();
}