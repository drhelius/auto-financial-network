targetScope = 'subscription'

@minLength(1)
@maxLength(64)
@description('azd environment name; used in tags.')
param environmentName string

@description('Resource group name.')
param resourceGroupName string = 'rg-afn'

@description('Region for every resource.')
param location string = 'swedencentral'

@description('Object ID of the deploying user (azd sets AZURE_PRINCIPAL_ID).')
param principalId string = ''

@allowed(['User', 'ServicePrincipal'])
param principalType string = 'User'

@description('Entra app registration used by Easy Auth (created by the preprovision hook).')
param authClientId string = ''
@secure()
param authClientSecret string = ''

@description('Comma-separated UPNs allowed to use the Studio and approve actions.')
param operators string = ''

param coreImageName string = ''
param agentsImageName string = ''
param webImageName string = ''

param reasoningCapacity int = 200
param volumeCapacity int = 300
@description('Also deploy gpt-5.4-mini and gpt-6.2-sol for the model bake-off.')
param deployBakeoffModels bool = true

@description('Azure SQL Database SKU name (DTU or vCore).')
param sqlSkuName string = 'S1'

// Service keys: generated on every provision and stored only as container app secrets.
@secure()
param keyWeb string = newGuid()
@secure()
param keyOrchestrator string = newGuid()
@secure()
param keyFloat string = newGuid()
@secure()
param keyFraud string = newGuid()
@secure()
param keyKyc string = newGuid()
@secure()
param keySupport string = newGuid()
@secure()
param keyReporting string = newGuid()

var tags = { 'azd-env-name': environmentName, project: 'autonomous-financial-network' }

resource rg 'Microsoft.Resources/resourceGroups@2024-03-01' = {
  name: resourceGroupName
  location: location
  tags: tags
}

module resources 'resources.bicep' = {
  name: 'afn-resources'
  scope: rg
  params: {
    location: location
    tags: tags
    principalId: principalId
    principalType: principalType
    authClientId: authClientId
    authClientSecret: authClientSecret
    operators: operators
    images: { core: coreImageName, agents: agentsImageName, web: webImageName }
    models: {
      reasoningCapacity: reasoningCapacity
      volumeCapacity: volumeCapacity
      bakeoff: deployBakeoffModels
    }
    sqlSkuName: sqlSkuName
    keys: {
      web: keyWeb
      orchestrator: keyOrchestrator
      float: keyFloat
      fraud: keyFraud
      kyc: keyKyc
      support: keySupport
      reporting: keyReporting
    }
  }
}

output AZURE_LOCATION string = location
output AZURE_TENANT_ID string = tenant().tenantId
output AZURE_RESOURCE_GROUP string = rg.name
output AZURE_CONTAINER_REGISTRY_ENDPOINT string = resources.outputs.acrLoginServer
output AZURE_AI_PROJECT_ENDPOINT string = resources.outputs.aiProjectEndpoint
output AZURE_AI_ACCOUNT_NAME string = resources.outputs.aiAccountName
output AFN_MODEL_REASONING string = resources.outputs.modelReasoning
output AFN_MODEL_VOLUME string = resources.outputs.modelVolume
output AFN_MODELS_AVAILABLE string = resources.outputs.modelsAvailable
output APPLICATIONINSIGHTS_CONNECTION_STRING string = resources.outputs.appInsightsConnectionString
output APPLICATIONINSIGHTS_RESOURCE_ID string = resources.outputs.appInsightsId
output WEB_FQDN string = resources.outputs.webFqdn
output SERVICE_WEB_URI string = 'https://${resources.outputs.webFqdn}'
