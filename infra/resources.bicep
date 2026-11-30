param location string
param tags object
param principalId string
param principalType string
param authClientId string
@secure()
param authClientSecret string
param operators string
@description('Image per service: { core, agents, web }. Empty = placeholder image.')
param images object
@description('Model settings: { reasoningCapacity, volumeCapacity, bakeoff }.')
param models object
param sqlSkuName string
@description('Service keys: { web, liquidity, fraud, kyc, support, reporting }.')
@secure()
param keys object

var token = toLower(uniqueString(subscription().id, resourceGroup().id, location))
var aiAccountName = 'ais-afn-${token}'
var aiProjectName = 'afn'
var appNames = {
  core: 'ca-afn-core-${token}'
  agents: 'ca-afn-agents-${token}'
  web: 'ca-afn-web-${token}'
}
var roles = {
  acrPull: '7f951dda-4ed3-4680-a7ca-43fe172d538d'
  azureAiUser: '53ca6127-db72-4b80-b1b0-d745d6d5456d'
  cognitiveServicesUser: 'a97b65f3-24c7-4388-baec-2e87135dc908'
  cognitiveServicesOpenAIUser: '5e0bd9bd-7b93-4f28-af87-19fc36ad61bd'
  logAnalyticsReader: '73c42c96-874c-492b-b04d-ab87d138a893'
}
var reasoningModel = { name: 'gpt-6.1-sol', version: '2026-09-29' }
var volumeModel = { name: 'gpt-6-luna', version: '2026-09-22' }
var bakeoffModels = [
  { name: 'gpt-5.4-mini', version: '2026-03-17' }
  { name: 'gpt-6.2-sol', version: '2026-11-17' }
]

// ---------------------------------------------------------------- Monitoring
resource logs 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: 'log-afn-${token}'
  location: location
  tags: tags
  properties: { sku: { name: 'PerGB2018' }, retentionInDays: 30 }
}

resource appInsights 'Microsoft.Insights/components@2020-02-02' = {
  name: 'appi-afn-${token}'
  location: location
  tags: tags
  kind: 'web'
  properties: { Application_Type: 'web', WorkspaceResourceId: logs.id }
}

// ---------------------------------------------------------------- Identities
// id-core is the only identity that reaches SQL (it is the SQL Entra admin). id-apps is used by agents and web.
resource idCore 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: 'id-afn-core-${token}'
  location: location
  tags: tags
}

resource idApps 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: 'id-afn-apps-${token}'
  location: location
  tags: tags
}

// ---------------------------------------------------------------- Foundry
resource aiAccount 'Microsoft.CognitiveServices/accounts@2025-06-01' = {
  name: aiAccountName
  location: location
  tags: tags
  kind: 'AIServices'
  sku: { name: 'S0' }
  identity: { type: 'SystemAssigned' }
  properties: {
    customSubDomainName: aiAccountName
    publicNetworkAccess: 'Enabled'
    allowProjectManagement: true
    disableLocalAuth: true
  }
}

// Deployments on one account are created one at a time (dependsOn chain).
resource reasoning 'Microsoft.CognitiveServices/accounts/deployments@2025-06-01' = {
  parent: aiAccount
  name: reasoningModel.name
  sku: { name: 'GlobalStandard', capacity: models.reasoningCapacity }
  properties: { model: { format: 'OpenAI', name: reasoningModel.name, version: reasoningModel.version } }
}

resource volume 'Microsoft.CognitiveServices/accounts/deployments@2025-06-01' = {
  parent: aiAccount
  name: volumeModel.name
  sku: { name: 'GlobalStandard', capacity: models.volumeCapacity }
  properties: { model: { format: 'OpenAI', name: volumeModel.name, version: volumeModel.version } }
  dependsOn: [reasoning]
}

@batchSize(1)
resource bakeoff 'Microsoft.CognitiveServices/accounts/deployments@2025-06-01' = [for m in bakeoffModels: if (models.bakeoff) {
  parent: aiAccount
  name: m.name
  sku: { name: 'GlobalStandard', capacity: 100 }
  properties: { model: { format: 'OpenAI', name: m.name, version: m.version } }
  dependsOn: [volume]
}]

resource aiProject 'Microsoft.CognitiveServices/accounts/projects@2025-06-01' = {
  parent: aiAccount
  name: aiProjectName
  location: location
  tags: tags
  identity: { type: 'SystemAssigned' }
  properties: {
    displayName: 'Autonomous Financial Network'
    description: 'AFN: agentic operations for a mobile-money outlet network (synthetic data)'
  }
  dependsOn: [volume]
}

// Foundry shows agent traces from this Application Insights.
resource projectAppInsightsConnection 'Microsoft.CognitiveServices/accounts/projects/connections@2025-06-01' = {
  parent: aiProject
  name: appInsights.name
  properties: {
    category: 'AppInsights'
    target: appInsights.id
    authType: 'ApiKey'
    isSharedToAll: true
    credentials: { key: appInsights.properties.ConnectionString }
    metadata: { ApiType: 'Azure', ResourceId: appInsights.id }
  }
}

resource projectTraceReader 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(appInsights.id, aiProject.id, roles.logAnalyticsReader)
  scope: appInsights
  properties: {
    principalId: aiProject.identity.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.logAnalyticsReader)
  }
}

// ---------------------------------------------------------------- SQL (private only, Entra-only)
resource sqlServer 'Microsoft.Sql/servers@2023-08-01' = {
  name: 'sql-afn-${token}'
  location: location
  tags: tags
  properties: {
    minimalTlsVersion: '1.2'
    publicNetworkAccess: 'Disabled'
    administrators: {
      administratorType: 'ActiveDirectory'
      azureADOnlyAuthentication: true
      login: idCore.name
      sid: idCore.properties.clientId
      tenantId: tenant().tenantId
      principalType: 'Application'
    }
  }
}

resource sqlDb 'Microsoft.Sql/servers/databases@2023-08-01' = {
  parent: sqlServer
  name: 'afn'
  location: location
  tags: tags
  sku: { name: sqlSkuName }
  properties: { zoneRedundant: false, requestedBackupStorageRedundancy: 'Local' }
}

// ---------------------------------------------------------------- Network
resource vnet 'Microsoft.Network/virtualNetworks@2024-05-01' = {
  name: 'vnet-afn-${token}'
  location: location
  tags: tags
  properties: {
    addressSpace: { addressPrefixes: ['10.40.0.0/16'] }
    subnets: [
      {
        name: 'snet-apps'
        properties: {
          addressPrefix: '10.40.0.0/23'
          delegations: [{ name: 'apps', properties: { serviceName: 'Microsoft.App/environments' } }]
        }
      }
      {
        name: 'snet-private-endpoints'
        properties: { addressPrefix: '10.40.2.0/24' }
      }
    ]
  }
}

resource sqlZone 'Microsoft.Network/privateDnsZones@2024-06-01' = {
  name: 'privatelink${environment().suffixes.sqlServerHostname}'
  location: 'global'
  tags: tags
}

resource sqlZoneLink 'Microsoft.Network/privateDnsZones/virtualNetworkLinks@2024-06-01' = {
  parent: sqlZone
  name: vnet.name
  location: 'global'
  tags: tags
  properties: { virtualNetwork: { id: vnet.id }, registrationEnabled: false }
}

resource sqlEndpoint 'Microsoft.Network/privateEndpoints@2024-05-01' = {
  name: 'pe-afn-sql-${token}'
  location: location
  tags: tags
  properties: {
    subnet: { id: vnet.properties.subnets[1].id }
    privateLinkServiceConnections: [{ name: 'sql', properties: { privateLinkServiceId: sqlServer.id, groupIds: ['sqlServer'] } }]
  }
}

resource sqlZoneGroup 'Microsoft.Network/privateEndpoints/privateDnsZoneGroups@2024-05-01' = {
  parent: sqlEndpoint
  name: 'default'
  properties: { privateDnsZoneConfigs: [{ name: 'sql', properties: { privateDnsZoneId: sqlZone.id } }] }
}

// ---------------------------------------------------------------- Containers
resource acr 'Microsoft.ContainerRegistry/registries@2023-07-01' = {
  name: 'crafn${token}'
  location: location
  tags: tags
  sku: { name: 'Basic' }
  properties: { adminUserEnabled: false, publicNetworkAccess: 'Enabled' }
}

resource acaEnv 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: 'cae-afn-${token}'
  location: location
  tags: tags
  properties: {
    workloadProfiles: [{ name: 'Consumption', workloadProfileType: 'Consumption' }]
    vnetConfiguration: { infrastructureSubnetId: vnet.properties.subnets[0].id, internal: false }
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: { customerId: logs.properties.customerId, sharedKey: logs.listKeys().primarySharedKey }
    }
  }
}

var projectEndpoint = 'https://${aiAccountName}.services.ai.azure.com/api/projects/${aiProjectName}'
var modelsAvailable = models.bakeoff ? '${reasoningModel.name},${volumeModel.name},${bakeoffModels[0].name},${bakeoffModels[1].name}' : '${reasoningModel.name},${volumeModel.name}'
var commonEnv = [
  { name: 'APPLICATIONINSIGHTS_CONNECTION_STRING', value: appInsights.properties.ConnectionString }
  { name: 'AFN_CORE_URL', value: 'http://${appNames.core}' }
  { name: 'AFN_AGENTS_URL', value: 'http://${appNames.agents}' }
  { name: 'LOG_LEVEL', value: 'INFO' }
]
var agentKeyEnv = [
  { name: 'AFN_KEY_LIQUIDITY', secretRef: 'key-liquidity' }
  { name: 'AFN_KEY_FRAUD', secretRef: 'key-fraud' }
  { name: 'AFN_KEY_KYC', secretRef: 'key-kyc' }
  { name: 'AFN_KEY_SUPPORT', secretRef: 'key-support' }
  { name: 'AFN_KEY_REPORTING', secretRef: 'key-reporting' }
]
var agentKeySecrets = {
  'key-liquidity': keys.liquidity
  'key-fraud': keys.fraud
  'key-kyc': keys.kyc
  'key-support': keys.support
  'key-reporting': keys.reporting
}

module coreApp 'modules/containerapp.bicep' = {
  name: 'app-core'
  params: {
    name: appNames.core
    location: location
    tags: tags
    serviceName: 'core'
    environmentId: acaEnv.id
    identityId: idCore.id
    identityClientId: idCore.properties.clientId
    registryServer: acr.properties.loginServer
    image: images.core
    ingress: 'internal'
    cpu: '1.0'
    memory: '2Gi'
    env: concat(commonEnv, [
      { name: 'AFN_STORE', value: 'sql' }
      { name: 'AFN_SQL_SERVER', value: sqlServer.properties.fullyQualifiedDomainName }
      { name: 'AFN_SQL_DATABASE', value: sqlDb.name }
    ])
    secrets: union(agentKeySecrets, { 'key-web': keys.web })
    secretEnv: concat(agentKeyEnv, [{ name: 'AFN_KEY_WEB', secretRef: 'key-web' }])
  }
  dependsOn: [coreAcrPull, sqlZoneGroup]
}

module agentsApp 'modules/containerapp.bicep' = {
  name: 'app-agents'
  params: {
    name: appNames.agents
    location: location
    tags: tags
    serviceName: 'agents'
    environmentId: acaEnv.id
    identityId: idApps.id
    identityClientId: idApps.properties.clientId
    registryServer: acr.properties.loginServer
    image: images.agents
    ingress: 'internal'
    cpu: '1.0'
    memory: '2Gi'
    env: concat(commonEnv, [
      { name: 'AZURE_AI_PROJECT_ENDPOINT', value: projectEndpoint }
      { name: 'AFN_MODEL_REASONING', value: reasoningModel.name }
      { name: 'AFN_MODEL_VOLUME', value: volumeModel.name }
      { name: 'AFN_MODELS_AVAILABLE', value: modelsAvailable }
      { name: 'AFN_BRAIN', value: 'foundry' }
    ])
    secrets: union(agentKeySecrets, { 'key-web': keys.web })
    secretEnv: concat(agentKeyEnv, [{ name: 'AFN_KEY_WEB', secretRef: 'key-web' }])
  }
  dependsOn: [appsAcrPull, appsAiRoles]
}

module webApp 'modules/containerapp.bicep' = {
  name: 'app-web'
  params: {
    name: appNames.web
    location: location
    tags: tags
    serviceName: 'web'
    environmentId: acaEnv.id
    identityId: idApps.id
    identityClientId: idApps.properties.clientId
    registryServer: acr.properties.loginServer
    image: images.web
    ingress: 'external'
    cpu: '0.5'
    memory: '1Gi'
    env: concat(commonEnv, [
      { name: 'AFN_OPERATORS', value: operators }
      { name: 'REQUIRE_EASY_AUTH', value: empty(authClientId) ? 'false' : 'true' }
      { name: 'AFN_FOUNDRY_PROJECT_ID', value: aiProject.id }
      { name: 'AFN_APPINSIGHTS_ID', value: appInsights.id }
      { name: 'AFN_MODELS_AVAILABLE', value: modelsAvailable }
    ])
    secrets: {
      'key-web': keys.web
      'microsoft-provider-authentication-secret': empty(authClientSecret) ? 'unused' : authClientSecret
    }
    secretEnv: [{ name: 'AFN_KEY_WEB', secretRef: 'key-web' }]
  }
  dependsOn: [appsAcrPull]
}

// Easy Auth: every page needs Entra sign-in except the health probe.
resource webAuth 'Microsoft.App/containerApps/authConfigs@2024-03-01' = if (!empty(authClientId)) {
  name: '${appNames.web}/current'
  properties: {
    platform: { enabled: true }
    globalValidation: { unauthenticatedClientAction: 'RedirectToLoginPage', redirectToProvider: 'azureactivedirectory', excludedPaths: ['/healthz'] }
    identityProviders: {
      azureActiveDirectory: {
        enabled: true
        registration: {
          clientId: authClientId
          clientSecretSettingName: 'microsoft-provider-authentication-secret'
          openIdIssuer: '${environment().authentication.loginEndpoint}${tenant().tenantId}/v2.0'
        }
        validation: { allowedAudiences: [authClientId, 'api://${authClientId}'] }
      }
    }
  }
  dependsOn: [webApp]
}

// ---------------------------------------------------------------- RBAC
resource coreAcrPull 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(acr.id, idCore.id, roles.acrPull)
  scope: acr
  properties: {
    principalId: idCore.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.acrPull)
  }
}

resource appsAcrPull 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(acr.id, idApps.id, roles.acrPull)
  scope: acr
  properties: {
    principalId: idApps.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.acrPull)
  }
}

var aiRoles = [roles.azureAiUser, roles.cognitiveServicesUser, roles.cognitiveServicesOpenAIUser]

resource appsAiRoles 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for r in aiRoles: {
  name: guid(aiAccount.id, idApps.id, r)
  scope: aiAccount
  properties: {
    principalId: idApps.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', r)
  }
}]

// The deploying user can run evaluations and local development against the same project.
resource userAiRoles 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for r in aiRoles: if (!empty(principalId)) {
  name: guid(aiAccount.id, principalId, r)
  scope: aiAccount
  properties: {
    principalId: principalId
    principalType: principalType
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', r)
  }
}]

// ---------------------------------------------------------------- Outputs
output aiAccountName string = aiAccount.name
output aiProjectEndpoint string = projectEndpoint
output modelReasoning string = reasoningModel.name
output modelVolume string = volumeModel.name
output modelsAvailable string = modelsAvailable
output acrLoginServer string = acr.properties.loginServer
output appInsightsConnectionString string = appInsights.properties.ConnectionString
output appInsightsId string = appInsights.id
output webFqdn string = webApp.outputs.fqdn
