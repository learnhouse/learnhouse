import type { IntegrationStates } from '@components/Dashboard/Pages/Integrations/types'

const NONE: IntegrationStates = {}

// OSS stub: these integrations require Enterprise Edition.
export function useEnterpriseIntegrationStates(): IntegrationStates {
  return NONE
}
