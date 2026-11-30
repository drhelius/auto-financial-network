param name string
param location string
param tags object
@description('azd service name (matches azure.yaml).')
param serviceName string
param environmentId string
param identityId string
param identityClientId string
param registryServer string
param image string = ''
@allowed(['internal', 'external'])
param ingress string
param cpu string = '0.5'
param memory string = '1Gi'
@description('Plain environment variables: [{ name, value }].')
param env array = []
@description('Secrets: { secretName: value }.')
@secure()
param secrets object = {}
@description('Env vars that read secrets: [{ name, secretRef }].')
param secretEnv array = []

resource app 'Microsoft.App/containerApps@2024-03-01' = {
  name: name
  location: location
  tags: union(tags, { 'azd-service-name': serviceName })
  identity: { type: 'UserAssigned', userAssignedIdentities: { '${identityId}': {} } }
  properties: {
    managedEnvironmentId: environmentId
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: {
        external: ingress == 'external'
        targetPort: 8000
        transport: 'auto'
        allowInsecure: ingress == 'internal'
      }
      registries: [{ server: registryServer, identity: identityId }]
      secrets: [for s in items(secrets): { name: s.key, value: s.value }]
    }
    template: {
      containers: [
        {
          name: serviceName
          image: empty(image) ? 'mcr.microsoft.com/k8se/quickstart:latest' : image
          resources: { cpu: json(cpu), memory: memory }
          env: concat([{ name: 'AZURE_CLIENT_ID', value: identityClientId }, { name: 'AFN_SERVICE', value: serviceName }], env, secretEnv)
          probes: empty(image) ? [] : [
            { type: 'Liveness', httpGet: { path: '/healthz', port: 8000 }, initialDelaySeconds: 10, periodSeconds: 30, failureThreshold: 5 }
          ]
        }
      ]
      scale: { minReplicas: 1, maxReplicas: 1 }
    }
  }
}

output name string = app.name
output fqdn string = app.properties.configuration.ingress.fqdn
