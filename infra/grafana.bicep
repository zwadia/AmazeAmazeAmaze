targetScope = 'resourceGroup'

// Dashboards for the telemetry database:
// - Grafana (upstream image, Vega panel plugin), reading through the read-only login grafana_ro.
//   Its own database (dashboards, users) lives on an Azure Files share, so edits made in Grafana persist.
//   infra/deploy-grafana.sh seeds the dashboards through Grafana's API; they are not mounted from files.
// - a recorder that stores the public market feeds in schema `market`
// - a manual job that creates both database logins from inside the VNet
param location string = 'westus3'
param vizEnvironmentName string = 'sol-aaa-viz-cae'
param telemetryEnvironmentName string = 'sol-aaa-cae'
param postgresHost string = 'sol-aaa-12221ecb-pg2.postgres.database.azure.com'
param postgresAdminUser string = 'soladmin'
param grafanaImage string = 'docker.io/grafana/grafana-oss:12.4.3@sha256:2e986801428cd689c2358605289c90ab37d2b39e24808874971f54c99bcdc412'
param postgresImage string = 'docker.io/library/postgres:16@sha256:ce81150802644ddfac1db4da9e63be6f2a3818aa6ee98a7a28838aeea65dc37a'
param vegaPlugin string = 'akdor1154-vega-panel@1.1.0'
@description('Image with Python, psycopg and CA certificates: the telemetry worker image, pinned by digest.')
param recorderImage string = 'solaaa12221ecb.azurecr.io/spacerace-ground@sha256:ff0422f04163355d3ca07453e959b594508f3ace0e7c1f9202f3d080f364e7cb'
param registryServer string = 'solaaa12221ecb.azurecr.io'
param registryPullIdentityName string = 'sol-aaa-runtime'
param spaceRaceApiUrl string = 'https://space-race.durableintel.com'
@secure()
@minLength(16)
param grafanaAdminPassword string
@secure()
@minLength(16)
param grafanaPgPassword string
@secure()
@minLength(16)
param marketPgPassword string
@secure()
@minLength(1)
param postgresAdminPassword string

var tags = {
  createdBy: 'freehand'
}

resource vizEnvironment 'Microsoft.App/managedEnvironments@2025-01-01' existing = {
  name: vizEnvironmentName
}

resource telemetryEnvironment 'Microsoft.App/managedEnvironments@2025-01-01' existing = {
  name: telemetryEnvironmentName
}

resource registryPullIdentity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' existing = {
  name: registryPullIdentityName
}

var postgresRoots = loadTextContent('../grafana/azure-postgres-roots.pem')
var datasources = loadTextContent('../grafana/provisioning/datasources/telemetry.yaml')
var recorderCode = loadTextContent('../market/recorder.py')

resource grafanaStorage 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: 'solaaaviz${uniqueString(resourceGroup().id)}'
  location: location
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

  resource files 'fileServices' = {
    name: 'default'

    resource share 'shares' = {
      name: 'grafana'
      properties: {
        shareQuota: 5
      }
    }
  }
}

resource grafanaData 'Microsoft.App/managedEnvironments/storages@2025-01-01' = {
  parent: vizEnvironment
  name: 'grafana'
  properties: {
    azureFile: {
      accountName: grafanaStorage.name
      accountKey: grafanaStorage.listKeys().keys[0].value
      shareName: grafanaStorage::files::share.name
      accessMode: 'ReadWrite'
    }
  }
}

resource grafana 'Microsoft.App/containerApps@2025-01-01' = {
  name: 'sol-aaa-grafana'
  location: location
  tags: tags
  properties: {
    environmentId: vizEnvironment.id
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: {
        external: true
        targetPort: 3000
        transport: 'auto'
        allowInsecure: false
      }
      secrets: [
        { name: 'grafana-admin-password', value: grafanaAdminPassword }
        { name: 'grafana-pg-password', value: grafanaPgPassword }
        { name: 'datasources', value: datasources }
      ]
    }
    template: {
      // Mounted secrets are read at start, so name the revision after their content: a change rolls a new one.
      revisionSuffix: 'c${uniqueString(datasources, grafanaImage, vegaPlugin)}'
      containers: [
        {
          name: 'grafana'
          image: grafanaImage
          resources: {
            cpu: json('0.5')
            memory: '1Gi'
          }
          env: [
            { name: 'GF_SECURITY_ADMIN_USER', value: 'admin' }
            { name: 'GF_SECURITY_ADMIN_PASSWORD', secretRef: 'grafana-admin-password' }
            { name: 'GRAFANA_PG_PASSWORD', secretRef: 'grafana-pg-password' }
            { name: 'GF_PLUGINS_PREINSTALL_SYNC', value: vegaPlugin }
            { name: 'GF_AUTH_ANONYMOUS_ENABLED', value: 'false' }
            { name: 'GF_USERS_ALLOW_SIGN_UP', value: 'false' }
            { name: 'GF_ANALYTICS_REPORTING_ENABLED', value: 'false' }
            { name: 'GF_ANALYTICS_CHECK_FOR_UPDATES', value: 'false' }
            { name: 'GF_USERS_DEFAULT_THEME', value: 'light' }
          ]
          volumeMounts: [
            { volumeName: 'datasources', mountPath: '/etc/grafana/provisioning/datasources' }
            { volumeName: 'data', mountPath: '/var/lib/grafana' }
          ]
        }
      ]
      volumes: [
        {
          name: 'datasources'
          storageType: 'Secret'
          secrets: [{ secretRef: 'datasources', path: 'telemetry.yaml' }]
        }
        {
          name: 'data'
          storageType: 'AzureFile'
          storageName: grafanaData.name
          // SQLite on SMB needs byte-range locks off; uid 472 is the grafana user.
          mountOptions: 'dir_mode=0777,file_mode=0777,uid=472,gid=472,mfsymlinks,nobrl,cache=none'
        }
      ]
      scale: {
        minReplicas: 1
        maxReplicas: 1
      }
    }
  }
}

// Records the public market feeds. No team token, no ingress.
resource recorder 'Microsoft.App/containerApps@2025-01-01' = {
  name: 'sol-aaa-market'
  location: location
  tags: tags
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: {
      '${registryPullIdentity.id}': {}
    }
  }
  properties: {
    environmentId: telemetryEnvironment.id
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      identitySettings: [
        {
          identity: registryPullIdentity.id
          lifecycle: 'None'
        }
      ]
      registries: [
        {
          server: registryServer
          identity: registryPullIdentity.id
        }
      ]
      secrets: [
        {
          name: 'database-url'
          value: 'postgresql://market_rw:${marketPgPassword}@${postgresHost}:5432/spacerace?sslmode=verify-full&sslrootcert=/certs/azure-postgres-roots.pem'
        }
        { name: 'recorder', value: recorderCode }
        { name: 'postgres-roots', value: postgresRoots }
      ]
    }
    template: {
      revisionSuffix: 'c${uniqueString(recorderCode, recorderImage)}'
      containers: [
        {
          name: 'recorder'
          image: recorderImage
          command: ['python', '/opt/market/recorder.py']
          resources: {
            cpu: json('0.25')
            memory: '0.5Gi'
          }
          env: [
            { name: 'DATABASE_URL', secretRef: 'database-url' }
            { name: 'SPACERACE_API_URL', value: spaceRaceApiUrl }
          ]
          volumeMounts: [
            { volumeName: 'code', mountPath: '/opt/market' }
            { volumeName: 'certs', mountPath: '/certs' }
          ]
        }
      ]
      volumes: [
        {
          name: 'code'
          storageType: 'Secret'
          secrets: [{ secretRef: 'recorder', path: 'recorder.py' }]
        }
        {
          name: 'certs'
          storageType: 'Secret'
          secrets: [{ secretRef: 'postgres-roots', path: 'azure-postgres-roots.pem' }]
        }
      ]
      scale: {
        minReplicas: 1
        maxReplicas: 1
      }
    }
  }
}

// Manual job in the telemetry environment (inside the VNet): creates or updates the database logins.
resource grantJob 'Microsoft.App/jobs@2025-01-01' = {
  name: 'sol-aaa-grafana-dbgrant'
  location: location
  tags: tags
  properties: {
    environmentId: telemetryEnvironment.id
    workloadProfileName: 'Consumption'
    configuration: {
      triggerType: 'Manual'
      manualTriggerConfig: {
        parallelism: 1
        replicaCompletionCount: 1
      }
      replicaTimeout: 300
      replicaRetryLimit: 0
      secrets: [
        { name: 'pg-admin-password', value: postgresAdminPassword }
        { name: 'grafana-pg-password', value: grafanaPgPassword }
        { name: 'market-pg-password', value: marketPgPassword }
        { name: 'postgres-roots', value: postgresRoots }
      ]
    }
    template: {
      containers: [
        {
          name: 'grant'
          image: postgresImage
          resources: {
            cpu: json('0.25')
            memory: '0.5Gi'
          }
          command: ['/bin/sh', '-c', 'printf "%s\\n" "$GRANT_SQL" | psql -X -v ro_pw="$RO_PW" -v market_pw="$MARKET_PW" -f -']
          env: [
            { name: 'PGHOST', value: postgresHost }
            { name: 'PGDATABASE', value: 'spacerace' }
            { name: 'PGUSER', value: postgresAdminUser }
            { name: 'PGSSLMODE', value: 'verify-full' }
            { name: 'PGSSLROOTCERT', value: '/certs/azure-postgres-roots.pem' }
            { name: 'PGPASSWORD', secretRef: 'pg-admin-password' }
            { name: 'RO_PW', secretRef: 'grafana-pg-password' }
            { name: 'MARKET_PW', secretRef: 'market-pg-password' }
            { name: 'GRANT_SQL', value: loadTextContent('../grafana/db-grant.sql') }
          ]
          volumeMounts: [
            { volumeName: 'certs', mountPath: '/certs' }
          ]
        }
      ]
      volumes: [
        {
          name: 'certs'
          storageType: 'Secret'
          secrets: [{ secretRef: 'postgres-roots', path: 'azure-postgres-roots.pem' }]
        }
      ]
    }
  }
}

output grafanaUrl string = 'https://${grafana.properties.configuration.ingress.fqdn}'
