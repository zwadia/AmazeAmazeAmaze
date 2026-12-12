targetScope = 'resourceGroup'

@minLength(1)
param containerAppName string
param containerAppsEnvironmentId string
@description('Azure region of the existing Container Apps environment.')
param location string
@minLength(1)
param runtimeIdentityId string
param registryServer string
@description('Full registry image reference, pinned to a Linux/amd64 manifest digest.')
param image string
@secure()
@minLength(1)
param databaseUrl string
@secure()
@minLength(1)
param spaceRaceApiToken string
@minLength(1)
param spaceRaceApiUrl string

resource containerApp 'Microsoft.App/containerApps@2025-01-01' = {
  name: containerAppName
  location: location
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: {
      '${runtimeIdentityId}': {}
    }
  }
  properties: {
    environmentId: containerAppsEnvironmentId
    configuration: {
      activeRevisionsMode: 'Single'
      // No ingress: the worker only initiates outbound connections.
      identitySettings: [
        {
          identity: runtimeIdentityId
          lifecycle: 'None'
        }
      ]
      registries: [
        {
          server: registryServer
          identity: runtimeIdentityId
        }
      ]
      secrets: [
        {
          name: 'database-url'
          value: databaseUrl
        }
        {
          name: 'spacerace-api-token'
          value: spaceRaceApiToken
        }
      ]
    }
    template: {
      containers: [
        {
          name: 'ground-worker'
          image: image
          resources: {
            cpu: json('0.25')
            memory: '0.5Gi'
          }
          env: [
            {
              name: 'DATABASE_URL'
              secretRef: 'database-url'
            }
            {
              name: 'SPACERACE_API_TOKEN'
              secretRef: 'spacerace-api-token'
            }
            {
              name: 'SPACERACE_API_URL'
              value: spaceRaceApiUrl
            }
          ]
        }
      ]
      scale: {
        minReplicas: 1
        maxReplicas: 1
      }
    }
  }
}
