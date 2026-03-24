targetScope = 'resourceGroup'

@description('Short prefix used for naming Azure resources.')
@minLength(3)
@maxLength(12)
param projectName string = 'ltxasync'

@description('Always-on control-plane region. Keep this near your preferred storage/control plane.')
param controlPlaneLocation string = 'centralindia'

@description('Spot worker region. East US is the current default because March 24, 2026 retail pricing and capacity signals favor it for NC24ads_A100_v4 Spot.')
param workerLocation string = 'eastus'

@description('Zone for the Spot worker and Premium SSD v2 data disk.')
param workerZone string = '1'

@description('Worker VM size for true LTX-2.3 22B.')
param workerVmSize string = 'Standard_NC24ads_A100_v4'

@description('Managed image id for the hardened Linux gold image.')
param managedImageId string

@description('Linux admin username for the worker VM.')
param adminUsername string = 'azureuser'

@secure()
@description('SSH public key for worker access.')
param adminPublicKey string

@secure()
param telegramBotToken string

param telegramAllowedChatId string

@secure()
param telegramWebhookSecret string

@secure()
param adminRetryToken string = ''

@description('Static CIDR allowed to SSH to the worker.')
param adminCidr string = '0.0.0.0/0'

@description('Premium SSD v2 size for model weights and cache.')
param workerWeightsDiskSizeGiB int = 512

@description('Spot max price. Set -1 to pay up to pay-as-you-go.')
param workerSpotMaxPrice int = -1

param tags object = {}

var suffix = uniqueString(subscription().subscriptionId, resourceGroup().id, projectName)
var normalizedProjectName = toLower(replace(projectName, '-', ''))
var storageAccountName = take('${normalizedProjectName}${suffix}', 24)
var functionPlanName = '${projectName}-func-plan'
var functionAppName = take('${projectName}-func-${suffix}', 60)
var insightsName = '${projectName}-appi'
var serviceBusNamespaceName = take('${projectName}-sb-${suffix}', 50)
var workerVmName = '${projectName}-worker-01'
var workerDiskName = '${projectName}-weights'
var virtualNetworkName = '${projectName}-vnet'
var subnetName = 'worker-subnet'
var publicIpName = '${projectName}-worker-pip'
var nsgName = '${projectName}-worker-nsg'
var nicName = '${projectName}-worker-nic'
var storageConnectionString = 'DefaultEndpointsProtocol=https;AccountName=${storageAccount.name};AccountKey=${storageAccount.listKeys().keys[0].value};EndpointSuffix=${environment().suffixes.storage}'

resource storageAccount 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: storageAccountName
  location: controlPlaneLocation
  tags: tags
  sku: {
    name: 'Standard_LRS'
  }
  kind: 'StorageV2'
  properties: {
    minimumTlsVersion: 'TLS1_2'
    allowBlobPublicAccess: false
    supportsHttpsTrafficOnly: true
  }
}

resource blobService 'Microsoft.Storage/storageAccounts/blobServices@2023-05-01' = {
  parent: storageAccount
  name: 'default'
}

resource jobsContainer 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01' = {
  parent: blobService
  name: 'jobs'
}

resource resultsContainer 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01' = {
  parent: blobService
  name: 'results'
}

resource tableService 'Microsoft.Storage/storageAccounts/tableServices@2023-05-01' = {
  parent: storageAccount
  name: 'default'
}

resource jobStateTable 'Microsoft.Storage/storageAccounts/tableServices/tables@2023-05-01' = {
  parent: tableService
  name: 'jobstate'
}

resource appInsights 'Microsoft.Insights/components@2020-02-02' = {
  name: insightsName
  location: controlPlaneLocation
  tags: tags
  kind: 'web'
  properties: {
    Application_Type: 'web'
    WorkspaceResourceId: null
  }
}

resource functionPlan 'Microsoft.Web/serverfarms@2023-12-01' = {
  name: functionPlanName
  location: controlPlaneLocation
  tags: tags
  sku: {
    name: 'Y1'
    tier: 'Dynamic'
  }
  kind: 'linux'
  properties: {
    reserved: true
  }
}

resource serviceBusNamespace 'Microsoft.ServiceBus/namespaces@2024-01-01' = {
  name: serviceBusNamespaceName
  location: controlPlaneLocation
  tags: tags
  sku: {
    name: 'Standard'
    tier: 'Standard'
  }
  properties: {
    publicNetworkAccess: 'Enabled'
  }
}

resource queue 'Microsoft.ServiceBus/namespaces/queues@2024-01-01' = {
  parent: serviceBusNamespace
  name: 'ltx-jobs'
  properties: {
    lockDuration: 'PT5M'
    maxDeliveryCount: 5
    requiresDuplicateDetection: true
    duplicateDetectionHistoryTimeWindow: 'PT10M'
    defaultMessageTimeToLive: 'P7D'
  }
}

resource publicIp 'Microsoft.Network/publicIPAddresses@2023-11-01' = {
  name: publicIpName
  location: workerLocation
  tags: tags
  sku: {
    name: 'Standard'
  }
  zones: [
    workerZone
  ]
  properties: {
    publicIPAllocationMethod: 'Static'
  }
}

resource networkSecurityGroup 'Microsoft.Network/networkSecurityGroups@2023-11-01' = {
  name: nsgName
  location: workerLocation
  tags: tags
  properties: {
    securityRules: [
      {
        name: 'AllowSsh'
        properties: {
          access: 'Allow'
          direction: 'Inbound'
          priority: 100
          protocol: 'Tcp'
          sourceAddressPrefix: adminCidr
          sourcePortRange: '*'
          destinationAddressPrefix: '*'
          destinationPortRange: '22'
        }
      }
    ]
  }
}

resource virtualNetwork 'Microsoft.Network/virtualNetworks@2023-11-01' = {
  name: virtualNetworkName
  location: workerLocation
  tags: tags
  properties: {
    addressSpace: {
      addressPrefixes: [
        '10.42.0.0/16'
      ]
    }
    subnets: [
      {
        name: subnetName
        properties: {
          addressPrefix: '10.42.1.0/24'
          networkSecurityGroup: {
            id: networkSecurityGroup.id
          }
        }
      }
    ]
  }
}

resource nic 'Microsoft.Network/networkInterfaces@2023-11-01' = {
  name: nicName
  location: workerLocation
  tags: tags
  properties: {
    ipConfigurations: [
      {
        name: 'ipconfig1'
        properties: {
          privateIPAllocationMethod: 'Dynamic'
          publicIPAddress: {
            id: publicIp.id
          }
          subnet: {
            id: virtualNetwork.properties.subnets[0].id
          }
        }
      }
    ]
  }
}

resource workerWeightsDisk 'Microsoft.Compute/disks@2024-03-02' = {
  name: workerDiskName
  location: workerLocation
  tags: tags
  sku: {
    name: 'PremiumV2_LRS'
  }
  zones: [
    workerZone
  ]
  properties: {
    creationData: {
      createOption: 'Empty'
    }
    diskSizeGB: workerWeightsDiskSizeGiB
    diskIOPSReadWrite: 5000
    diskMBpsReadWrite: 200
  }
}

resource workerVm 'Microsoft.Compute/virtualMachines@2024-03-01' = {
  name: workerVmName
  location: workerLocation
  tags: union(tags, {
    'ltx-role': 'worker'
    'worker-region-defaulted-on': '2026-03-24'
  })
  zones: [
    workerZone
  ]
  identity: {
    type: 'SystemAssigned'
  }
  properties: {
    hardwareProfile: {
      vmSize: workerVmSize
    }
    priority: 'Spot'
    evictionPolicy: 'Deallocate'
    billingProfile: {
      maxPrice: workerSpotMaxPrice
    }
    osProfile: {
      computerName: workerVmName
      adminUsername: adminUsername
      linuxConfiguration: {
        disablePasswordAuthentication: true
        ssh: {
          publicKeys: [
            {
              path: '/home/${adminUsername}/.ssh/authorized_keys'
              keyData: adminPublicKey
            }
          ]
        }
      }
    }
    storageProfile: {
      imageReference: {
        id: managedImageId
      }
      osDisk: {
        createOption: 'FromImage'
        managedDisk: {
          storageAccountType: 'Premium_LRS'
        }
        deleteOption: 'Delete'
      }
      dataDisks: [
        {
          lun: 0
          createOption: 'Attach'
          managedDisk: {
            id: workerWeightsDisk.id
          }
          deleteOption: 'Detach'
        }
      ]
    }
    networkProfile: {
      networkInterfaces: [
        {
          id: nic.id
          properties: {
            primary: true
          }
        }
      ]
    }
  }
}

resource functionApp 'Microsoft.Web/sites@2023-12-01' = {
  name: functionAppName
  location: controlPlaneLocation
  tags: union(tags, {
    'ltx-role': 'control-plane'
    'worker-region': workerLocation
  })
  kind: 'functionapp,linux'
  identity: {
    type: 'SystemAssigned'
  }
  properties: {
    httpsOnly: true
    serverFarmId: functionPlan.id
    siteConfig: {
      linuxFxVersion: 'Python|3.11'
      minTlsVersion: '1.2'
      appSettings: [
        {
          name: 'APPINSIGHTS_INSTRUMENTATIONKEY'
          value: appInsights.properties.InstrumentationKey
        }
        {
          name: 'APPLICATIONINSIGHTS_CONNECTION_STRING'
          value: appInsights.properties.ConnectionString
        }
        {
          name: 'AzureWebJobsStorage'
          value: storageConnectionString
        }
        {
          name: 'FUNCTIONS_WORKER_RUNTIME'
          value: 'python'
        }
        {
          name: 'WEBSITE_RUN_FROM_PACKAGE'
          value: '1'
        }
        {
          name: 'TELEGRAM_BOT_TOKEN'
          value: telegramBotToken
        }
        {
          name: 'TELEGRAM_ALLOWED_CHAT_ID'
          value: telegramAllowedChatId
        }
        {
          name: 'TELEGRAM_WEBHOOK_SECRET'
          value: telegramWebhookSecret
        }
        {
          name: 'ADMIN_RETRY_TOKEN'
          value: adminRetryToken
        }
        {
          name: 'AZURE_STORAGE_ACCOUNT_URL'
          value: 'https://${storageAccount.name}.blob.${environment().suffixes.storage}'
        }
        {
          name: 'AZURE_SERVICE_BUS_NAMESPACE'
          value: '${serviceBusNamespace.name}.servicebus.windows.net'
        }
        {
          name: 'AZURE_SERVICE_BUS_QUEUE_NAME'
          value: queue.name
        }
        {
          name: 'AZURE_TABLE_NAME'
          value: jobStateTable.name
        }
        {
          name: 'AZURE_JOBS_CONTAINER_NAME'
          value: jobsContainer.name
        }
        {
          name: 'AZURE_RESULTS_CONTAINER_NAME'
          value: resultsContainer.name
        }
        {
          name: 'AZURE_SUBSCRIPTION_ID'
          value: subscription().subscriptionId
        }
        {
          name: 'AZURE_RESOURCE_GROUP_NAME'
          value: resourceGroup().name
        }
        {
          name: 'AZURE_WORKER_VM_NAME'
          value: workerVm.name
        }
        {
          name: 'WORKFLOW_TEMPLATE_PATH'
          value: 'workflows/ltx-2.3-image-to-video.json'
        }
      ]
    }
  }
}

output functionAppName string = functionApp.name
output serviceBusNamespace string = serviceBusNamespace.name
output storageAccount string = storageAccount.name
output workerVmName string = workerVm.name
output workerPublicIp string = publicIp.properties.ipAddress
