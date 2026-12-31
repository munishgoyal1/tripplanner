#!/usr/bin/env pwsh
<#
.SYNOPSIS
  Cutover hook for DNS that a person edits by hand (Namecheap).

.DESCRIPTION
  Prints the exact records, then waits until both names resolve to the target.
  It never edits DNS. Add the asuid TXT records before the cutover: they do not
  affect traffic, and Azure needs them to accept the domains.
#>
param(
    [Parameter(Mandatory)][string]$TargetHostname,
    [Parameter(Mandatory)][string]$Apex,
    [Parameter(Mandatory)][string]$Www,
    [int]$TimeoutMinutes = 60,
    [int]$PollSeconds = 20
)

$ErrorActionPreference = "Stop"

function Resolve-Ipv4 {
    param([Parameter(Mandatory)][string]$Name)
    try {
        return @([System.Net.Dns]::GetHostAddresses($Name) |
            Where-Object { $_.AddressFamily -eq 'InterNetwork' } |
            ForEach-Object { $_.IPAddressToString } | Sort-Object)
    } catch { return @() }
}

$expected = @(Resolve-Ipv4 $TargetHostname)
if ($expected.Count -eq 0) { throw "Cannot resolve the target host $TargetHostname." }
$verificationId = az containerapp show-custom-domain-verification-id --output tsv
if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($verificationId)) {
    throw "Could not read the target subscription's domain verification ID."
}

Write-Host "Set these DNS records for ${Apex}:"
Write-Host "  A      @          $($expected[0])"
Write-Host "  CNAME  www        $TargetHostname"
Write-Host "  TXT    asuid      $verificationId"
Write-Host "  TXT    asuid.www  $verificationId"

$deadline = (Get-Date).AddMinutes($TimeoutMinutes)
while ($true) {
    $pending = @(@($Apex, $Www) | Where-Object {
        $actual = @(Resolve-Ipv4 $_)
        $actual.Count -eq 0 -or @($actual | Where-Object { $_ -notin $expected }).Count -gt 0
    })
    if ($pending.Count -eq 0) { break }
    if ((Get-Date) -ge $deadline) { throw "DNS still does not point at the target: $($pending -join ', ')." }
    Write-Host "Waiting for DNS: $($pending -join ', ')"
    Start-Sleep -Seconds $PollSeconds
}
Write-Host "DNS points at $TargetHostname."
$global:LASTEXITCODE = 0
