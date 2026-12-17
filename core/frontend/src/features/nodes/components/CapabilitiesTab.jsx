/**
 * Module: CapabilitiesTab
 * Purpose: The Capabilities tab of the Node settings dialog: what the Node
 *          reports it can capture from, grouped by kind, read only.
 * Owner: Full Stack team
 */
import { EMPTY_MESSAGE, UNKNOWN_MESSAGE, capabilityDetail, capabilityStatus, groupCapabilities } from '../lib/capabilities.js'

/**
 * @param {object} props
 * @param {object} props.node UI node; node.capabilities is an array or null.
 */
export default function CapabilitiesTab({ node }) {
  const groups = groupCapabilities(node.capabilities)
  if (groups === null) return <div className="ns-pane"><p className="ns-text">{UNKNOWN_MESSAGE}</p></div>
  if (groups.length === 0) return <div className="ns-pane"><p className="ns-text">{EMPTY_MESSAGE}</p></div>
  return (
    <div className="ns-pane">
      {groups.map((group) => (
        <section key={group.kind} className="cap-group" aria-label={group.label}>
          <h3 className="cap-heading">{group.label}</h3>
          <ul className="cap-list">
            {group.items.map((item) => {
              const status = capabilityStatus(item)
              const secondary = capabilityDetail(item)
              return (
                <li key={item.id} className="cap-row">
                  <span className="cap-main">
                    <span className="cap-name">{item.name}</span>
                    {(secondary || item.detail?.uplink) && (
                      <span className="cap-sub">
                        {secondary && <span className={item.kind === 'decoders' ? undefined : 'mono'}>{secondary}</span>}
                        {item.detail?.uplink && <span className="cap-tag">Uplink to Core</span>}
                      </span>
                    )}
                  </span>
                  <span className={`cap-status is-${status.tone}`}>{status.text}</span>
                </li>
              )
            })}
          </ul>
        </section>
      ))}
    </div>
  )
}
