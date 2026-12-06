/**
 * Module: injectionDomains
 * Purpose: The injection domains shown as sub-tabs of the Injection view.
 *          Their pages live in ./pages and are owned by the Injection
 *          team, like everything else under features/injection/.
 * Owner: Full Stack team
 *
 * To add a domain (e.g. SPI): build its page in ./pages/, import
 * it below, and add { id, label, component }. The page receives
 * { isCapturing }.
 */
import NetworkInjection from './pages/NetworkInjection'
import UartInjection from './pages/UartInjection'

export const INJECTION_DOMAINS = [
  { id: 'network', label: 'Network', component: NetworkInjection },
  { id: 'uart', label: 'UART', component: UartInjection },
]

/**
 * @param {string} domainId
 * @returns {object | undefined} The registered domain with that id.
 */
export function findDomainById(domainId) {
  return INJECTION_DOMAINS.find((domain) => domain.id === domainId)
}
