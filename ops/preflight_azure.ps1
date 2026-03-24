param(
    [string]$ControlPlaneLocation = "centralindia",
    [string[]]$WorkerLocations = @("eastus", "centralus", "northeurope", "centralindia"),
    [string]$VmSku = "Standard_NC24ads_A100_v4",
    [string]$Zone = "1"
)

$ErrorActionPreference = "Stop"

function Get-SpotPrice {
    param([string]$Region)

    $url = "https://prices.azure.com/api/retail/prices?`$filter=serviceName eq 'Virtual Machines' and armRegionName eq '$Region' and armSkuName eq '$VmSku'"
    $items = (Invoke-RestMethod -Uri $url).Items
    $linuxSpot = $items |
        Where-Object { $_.skuName -eq "$VmSku Spot" -and $_.productName -like "*Linux*" } |
        Sort-Object unitPrice |
        Select-Object -First 1

    if (-not $linuxSpot) {
        return $null
    }

    return [PSCustomObject]@{
        Region = $Region
        SpotPriceUsd = [double]$linuxSpot.unitPrice
        Currency = $linuxSpot.currencyCode
    }
}

function Test-VmSkuZone {
    param([string]$Region)

    $query = "[?name=='$VmSku'].locationInfo[0].zones"
    $zones = az vm list-skus --location $Region --size $VmSku --all --query $query -o json | ConvertFrom-Json
    $flatZones = @($zones | ForEach-Object { $_ }) | Where-Object { $_ }
    return $flatZones -contains $Zone
}

function Test-PremiumV2Zone {
    param([string]$Region)

    $query = "[?name=='PremiumV2_LRS' && locationInfo[0].location=='$Region'].locationInfo[0].zones"
    $zones = az vm list-skus --resource-type disks --query $query -o json | ConvertFrom-Json
    $flatZones = @($zones | ForEach-Object { $_ }) | Where-Object { $_ }
    return $flatZones -contains $Zone
}

$report = foreach ($region in $WorkerLocations) {
    [PSCustomObject]@{
        Region = $region
        VmSkuZoneOkay = Test-VmSkuZone -Region $region
        PremiumV2ZoneOkay = Test-PremiumV2Zone -Region $region
        SpotPriceUsd = (Get-SpotPrice -Region $region).SpotPriceUsd
    }
}

"Control plane location: $ControlPlaneLocation"
"Requested worker zone: $Zone"
""
$report | Sort-Object SpotPriceUsd | Format-Table -AutoSize

$recommended = $report | Where-Object { $_.VmSkuZoneOkay -and $_.PremiumV2ZoneOkay } | Sort-Object SpotPriceUsd | Select-Object -First 1
if ($recommended) {
    ""
    "Recommended worker location today: $($recommended.Region) at approximately $$($recommended.SpotPriceUsd)/hr"
} else {
    ""
    "No tested worker region satisfied both the VM SKU and Premium SSD v2 zone check."
    exit 1
}
