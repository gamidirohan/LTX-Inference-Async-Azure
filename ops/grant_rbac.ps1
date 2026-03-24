param(
    [Parameter(Mandatory = $true)][string]$ResourceGroup,
    [Parameter(Mandatory = $true)][string]$FunctionAppName,
    [Parameter(Mandatory = $true)][string]$WorkerVmName,
    [Parameter(Mandatory = $true)][string]$StorageAccountName,
    [Parameter(Mandatory = $true)][string]$ServiceBusNamespace
)

$ErrorActionPreference = "Stop"

$subscriptionId = az account show --query id -o tsv
$functionPrincipalId = az functionapp identity show --resource-group $ResourceGroup --name $FunctionAppName --query principalId -o tsv
$workerPrincipalId = az vm identity show --resource-group $ResourceGroup --name $WorkerVmName --query principalId -o tsv

$storageScope = "/subscriptions/$subscriptionId/resourceGroups/$ResourceGroup/providers/Microsoft.Storage/storageAccounts/$StorageAccountName"
$serviceBusScope = "/subscriptions/$subscriptionId/resourceGroups/$ResourceGroup/providers/Microsoft.ServiceBus/namespaces/$ServiceBusNamespace"
$resourceGroupScope = "/subscriptions/$subscriptionId/resourceGroups/$ResourceGroup"

$assignments = @(
    @{ PrincipalId = $functionPrincipalId; Role = "Storage Blob Data Contributor"; Scope = $storageScope },
    @{ PrincipalId = $functionPrincipalId; Role = "Storage Table Data Contributor"; Scope = $storageScope },
    @{ PrincipalId = $functionPrincipalId; Role = "Azure Service Bus Data Sender"; Scope = $serviceBusScope },
    @{ PrincipalId = $functionPrincipalId; Role = "Virtual Machine Contributor"; Scope = $resourceGroupScope },
    @{ PrincipalId = $workerPrincipalId; Role = "Storage Blob Data Contributor"; Scope = $storageScope },
    @{ PrincipalId = $workerPrincipalId; Role = "Storage Table Data Contributor"; Scope = $storageScope },
    @{ PrincipalId = $workerPrincipalId; Role = "Azure Service Bus Data Receiver"; Scope = $serviceBusScope },
    @{ PrincipalId = $workerPrincipalId; Role = "Virtual Machine Contributor"; Scope = $resourceGroupScope }
)

foreach ($assignment in $assignments) {
    az role assignment create `
        --assignee-object-id $assignment.PrincipalId `
        --assignee-principal-type ServicePrincipal `
        --role $assignment.Role `
        --scope $assignment.Scope | Out-Null
}

"RBAC assignment complete."
