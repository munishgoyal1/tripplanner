@description('Globally unique name for the Cosmos DB account.')
param accountName string

@description('Azure region for the Cosmos DB account.')
param location string

@description('Environment database names hosted by this account.')
param databaseNames array

@description('''Shared throughput for each environment database, positionally
matching databaseNames. DERIVED -- see infra/billing-guardrails.json azure.cosmos,
written by scripts/derive_limits.py from the INR ceilings. Do not hand-tune: a
number raised here and nowhere else drifts from the budget it is meant to serve.
Cosmos rejects a shared database below 400 RU/s; the derivation clamps to that
floor (cosmosSizing.minimumRuPerSecond) and tests/test_limits_derivation.py
asserts it, since @minValue cannot decorate an array parameter.''')
param databaseThroughputs int[]

@description('''Existing containers, as <database>/<container>, whose partition key has
version 2. Azure rejects any change to a partition key, so the version must be
restated. deploy-data.ps1 fills this from the live account.''')
param partitionKeyV2Containers array = []

resource account 'Microsoft.DocumentDB/databaseAccounts@2024-05-15' = {
  name: accountName
  location: location
  kind: 'GlobalDocumentDB'
  properties: {
    databaseAccountOfferType: 'Standard'
    enableFreeTier: true
    consistencyPolicy: {
      defaultConsistencyLevel: 'Session'
    }
    locations: [
      {
        locationName: location
        failoverPriority: 0
        isZoneRedundant: false
      }
    ]
    publicNetworkAccess: 'Enabled'
    disableLocalAuth: false
    minimalTlsVersion: 'Tls12'
  }
}

resource databases 'Microsoft.DocumentDB/databaseAccounts/sqlDatabases@2024-05-15' = [for (databaseName, index) in databaseNames: {
  parent: account
  name: databaseName
  properties: {
    resource: {
      id: databaseName
    }
    options: {
      throughput: databaseThroughputs[index]
    }
  }
}]

resource usersContainers 'Microsoft.DocumentDB/databaseAccounts/sqlDatabases/containers@2024-05-15' = [for (databaseName, index) in databaseNames: {
  parent: databases[index]
  name: 'users'
  properties: {
    resource: {
      id: 'users'
      partitionKey: union({
        paths: ['/user_id']
        kind: 'Hash'
      }, contains(partitionKeyV2Containers, '${databaseName}/users') ? { version: 2 } : {})
    }
  }
}]

resource tripsContainers 'Microsoft.DocumentDB/databaseAccounts/sqlDatabases/containers@2024-05-15' = [for (databaseName, index) in databaseNames: {
  parent: databases[index]
  name: 'trips'
  properties: {
    resource: {
      id: 'trips'
      partitionKey: union({
        paths: ['/user_id']
        kind: 'Hash'
      }, contains(partitionKeyV2Containers, '${databaseName}/trips') ? { version: 2 } : {})
    }
  }
}]

// Traveller document details — extracted fields only, never an original file.
resource documentsContainers 'Microsoft.DocumentDB/databaseAccounts/sqlDatabases/containers@2024-05-15' = [for (databaseName, index) in databaseNames: {
  parent: databases[index]
  name: 'documents'
  properties: {
    resource: {
      id: 'documents'
      partitionKey: union({
        paths: ['/user_id']
        kind: 'Hash'
      }, contains(partitionKeyV2Containers, '${databaseName}/documents') ? { version: 2 } : {})
    }
  }
}]

resource placesCacheContainers 'Microsoft.DocumentDB/databaseAccounts/sqlDatabases/containers@2024-05-15' = [for (databaseName, index) in databaseNames: {
  parent: databases[index]
  name: 'places_cache'
  properties: {
    resource: {
      id: 'places_cache'
      partitionKey: union({
        paths: ['/user_id']
        kind: 'Hash'
      }, contains(partitionKeyV2Containers, '${databaseName}/places_cache') ? { version: 2 } : {})
    }
  }
}]

resource sharedTripsContainers 'Microsoft.DocumentDB/databaseAccounts/sqlDatabases/containers@2024-05-15' = [for (databaseName, index) in databaseNames: {
  parent: databases[index]
  name: 'shared_trips'
  properties: {
    resource: {
      id: 'shared_trips'
      partitionKey: union({
        paths: ['/user_id']
        kind: 'Hash'
      }, contains(partitionKeyV2Containers, '${databaseName}/shared_trips') ? { version: 2 } : {})
    }
  }
}]

resource toolCacheContainers 'Microsoft.DocumentDB/databaseAccounts/sqlDatabases/containers@2024-05-15' = [for (databaseName, index) in databaseNames: {
  parent: databases[index]
  name: 'tool_cache'
  properties: {
    resource: {
      id: 'tool_cache'
      partitionKey: union({
        paths: ['/user_id']
        kind: 'Hash'
      }, contains(partitionKeyV2Containers, '${databaseName}/tool_cache') ? { version: 2 } : {})
    }
  }
}]

resource auditContainers 'Microsoft.DocumentDB/databaseAccounts/sqlDatabases/containers@2024-05-15' = [for (databaseName, index) in databaseNames: {
  parent: databases[index]
  name: 'audit_events'
  properties: {
    resource: {
      id: 'audit_events'
      partitionKey: union({
        paths: ['/user_id']
        kind: 'Hash'
      }, contains(partitionKeyV2Containers, '${databaseName}/audit_events') ? { version: 2 } : {})
      defaultTtl: 7776000
    }
  }
}]

resource providerUsageContainers 'Microsoft.DocumentDB/databaseAccounts/sqlDatabases/containers@2024-05-15' = [for (databaseName, index) in databaseNames: {
  parent: databases[index]
  name: 'provider_usage'
  properties: {
    resource: {
      id: 'provider_usage'
      partitionKey: union({
        paths: ['/user_id']
        kind: 'Hash'
      }, contains(partitionKeyV2Containers, '${databaseName}/provider_usage') ? { version: 2 } : {})
      defaultTtl: 7776000
      // Index only what queries filter on. A trip-building turn writes one ~150 KB
      // document of nested call entries and telemetry events; indexing every one
      // of those values is most of that write's RU, and nothing queries them.
      // Must match _CONTAINER_INDEXING in src/tripplanner/storage_cosmos.py.
      indexingPolicy: {
        indexingMode: 'consistent'
        automatic: true
        includedPaths: [
          { path: '/occurred_at/?' }
          { path: '/environment/?' }
          { path: '/interaction_id/?' }
        ]
        excludedPaths: [
          { path: '/*' }
        ]
      }
    }
  }
}]

resource flightRecorderContainers 'Microsoft.DocumentDB/databaseAccounts/sqlDatabases/containers@2024-05-15' = [for (databaseName, index) in databaseNames: {
  parent: databases[index]
  name: 'flight_recorder'
  properties: {
    resource: {
      id: 'flight_recorder'
      partitionKey: union({
        paths: ['/user_id']
        kind: 'Hash'
      }, contains(partitionKeyV2Containers, '${databaseName}/flight_recorder') ? { version: 2 } : {})
      // 180 days; matches _TTL in src/tripplanner/flight_recorder.py.
      defaultTtl: 15552000
    }
  }
}]

resource tripFeedbackContainers 'Microsoft.DocumentDB/databaseAccounts/sqlDatabases/containers@2024-05-15' = [for (databaseName, index) in databaseNames: {
  parent: databases[index]
  name: 'trip_feedback'
  properties: {
    resource: {
      id: 'trip_feedback'
      partitionKey: union({
        paths: ['/user_id']
        kind: 'Hash'
      }, contains(partitionKeyV2Containers, '${databaseName}/trip_feedback') ? { version: 2 } : {})
    }
  }
}]

resource publicDemoRunsContainers 'Microsoft.DocumentDB/databaseAccounts/sqlDatabases/containers@2024-05-15' = [for (databaseName, index) in databaseNames: {
  parent: databases[index]
  name: 'public_demo_runs'
  properties: {
    resource: {
      id: 'public_demo_runs'
      partitionKey: union({
        paths: ['/user_id']
        kind: 'Hash'
      }, contains(partitionKeyV2Containers, '${databaseName}/public_demo_runs') ? { version: 2 } : {})
    }
  }
}]

// These three were previously created at runtime by
// storage_cosmos._container()'s create_container_if_not_exists, so they never
// appeared in any throughput plan even though trip_costs is the cost ledger's
// hot path. Declaring them keeps the provisioned container set equal to the one
// cosmosSizing.tripOpProfile prices.
resource tripCostsContainers 'Microsoft.DocumentDB/databaseAccounts/sqlDatabases/containers@2024-05-15' = [for (databaseName, index) in databaseNames: {
  parent: databases[index]
  name: 'trip_costs'
  properties: {
    resource: {
      id: 'trip_costs'
      partitionKey: union({
        paths: ['/user_id']
        kind: 'Hash'
      }, contains(partitionKeyV2Containers, '${databaseName}/trip_costs') ? { version: 2 } : {})
    }
  }
}]

resource alertEventsContainers 'Microsoft.DocumentDB/databaseAccounts/sqlDatabases/containers@2024-05-15' = [for (databaseName, index) in databaseNames: {
  parent: databases[index]
  name: 'alert_events'
  properties: {
    resource: {
      id: 'alert_events'
      partitionKey: union({
        paths: ['/user_id']
        kind: 'Hash'
      }, contains(partitionKeyV2Containers, '${databaseName}/alert_events') ? { version: 2 } : {})
      // 180 days; matches _CONTAINER_TTLS in src/tripplanner/storage_cosmos.py.
      defaultTtl: 15552000
    }
  }
}]

resource productEventsContainers 'Microsoft.DocumentDB/databaseAccounts/sqlDatabases/containers@2024-05-15' = [for (databaseName, index) in databaseNames: {
  parent: databases[index]
  name: 'product_events'
  properties: {
    resource: {
      id: 'product_events'
      partitionKey: union({
        paths: ['/user_id']
        kind: 'Hash'
      }, contains(partitionKeyV2Containers, '${databaseName}/product_events') ? { version: 2 } : {})
      defaultTtl: 7776000
    }
  }
}]

output accountName string = account.name
output endpoint string = account.properties.documentEndpoint
output databaseNames array = [for (databaseName, index) in databaseNames: databases[index].name]
