import { useCallback, useEffect, useRef, useState } from "react";

// Places API (New). Google projects created after March 2025 cannot use the
// legacy PlacesService / Autocomplete classes. Every call here counts against the
// project's small daily quota, so lookups are debounced and return nothing on error.
const PLACE_FIELDS = ["id", "displayName", "types", "location", "formattedAddress", "rating", "photos"];
const MIN_INPUT_LENGTH = 3;
const DEBOUNCE_MS = 400;

export interface StopSuggestion {
  id: string;
  text: string;
  prediction: any;
}

export async function findPlaceByText(
  google: any,
  query: string,
  bias?: { lat: number; lng: number } | null,
): Promise<any | null> {
  try {
    const { places } = await google.maps.places.Place.searchByText({
      textQuery: query,
      fields: PLACE_FIELDS,
      maxResultCount: 1,
      ...(bias ? { locationBias: bias } : {}),
    });
    return places?.[0] ?? null;
  } catch {
    return null;
  }
}

async function withDetails(place: any): Promise<any | null> {
  try {
    await place.fetchFields({ fields: PLACE_FIELDS });
    return place;
  } catch {
    return null;
  }
}

export function fetchPlaceById(google: any, id: string): Promise<any | null> {
  return withDetails(new google.maps.places.Place({ id }));
}

/** Debounced place suggestions for the stop search box. */
export function useStopSuggestions(getMap: () => any, onPlace: (place: any) => void) {
  const [suggestions, setSuggestions] = useState<StopSuggestion[]>([]);
  const timerRef = useRef<number | null>(null);
  const requestRef = useRef(0);
  const tokenRef = useRef<any>(null);

  const clear = useCallback(() => {
    requestRef.current += 1;
    if (timerRef.current !== null) window.clearTimeout(timerRef.current);
    timerRef.current = null;
    setSuggestions([]);
  }, []);

  useEffect(() => clear, [clear]);

  const search = useCallback(
    (value: string) => {
      clear();
      const places = window.google?.maps?.places;
      const input = value.trim();
      if (!places?.AutocompleteSuggestion || input.length < MIN_INPUT_LENGTH) return;
      const request = requestRef.current;
      timerRef.current = window.setTimeout(async () => {
        try {
          // One token covers the keystrokes and the details lookup that ends them.
          tokenRef.current ??= new places.AutocompleteSessionToken();
          const bounds = getMap()?.getBounds?.();
          const result = await places.AutocompleteSuggestion.fetchAutocompleteSuggestions({
            input,
            sessionToken: tokenRef.current,
            ...(bounds ? { locationBias: bounds } : {}),
          });
          if (request !== requestRef.current) return;
          setSuggestions(
            (result.suggestions ?? [])
              .map((suggestion: any) => suggestion.placePrediction)
              .filter(Boolean)
              .map((prediction: any) => ({
                id: String(prediction.placeId),
                text: prediction.text.toString(),
                prediction,
              })),
          );
        } catch {
          // Over quota or offline: the typed name can still be added by hand.
        }
      }, DEBOUNCE_MS);
    },
    [clear, getMap],
  );

  const pick = useCallback(
    async (suggestion: StopSuggestion) => {
      clear();
      const request = requestRef.current;
      tokenRef.current = null;
      const place = await withDetails(suggestion.prediction.toPlace());
      if (place && request === requestRef.current) onPlace(place);
    },
    [clear, onPlace],
  );

  return { suggestions, search, pick, clear };
}
