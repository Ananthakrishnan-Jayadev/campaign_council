// Event types from CONTRACT.md

/** @typedef {'system' | 'research' | 'debate' | 'moderator' | 'governance' | 'human_review' | 'action'} Phase */
/** @typedef {'started' | 'running' | 'done' | 'error' | 'approved' | 'vetoed' | 'needs_review'} EventStatus */

/**
 * @typedef {Object} Event
 * @property {string} eventId - Unique UUID
 * @property {string} ts - ISO 8601 timestamp
 * @property {string} runId - Run identifier
 * @property {Phase} phase - Event phase
 * @property {string} agentName - Agent name
 * @property {EventStatus} status - Event status
 * @property {Object} payload - Phase-specific payload
 */

/**
 * @typedef {Object} ResearchPayload
 * @property {string} [message]
 * @property {string} [summary]
 * @property {string[]} [findings]
 * @property {Source[]} [sources]
 * @property {Object} [metrics]
 */

/**
 * @typedef {Object} Source
 * @property {string} title
 * @property {string} url
 */

/**
 * @typedef {Object} DebatePayload
 * @property {string} [speaker] - "Bull" | "Bear"
 * @property {number} [round]
 * @property {string} [argument]
 */

/**
 * @typedef {Object} ModeratorPayload
 * @property {string} recommendation - "pursue" | "pursue_with_conditions" | "do_not_pursue"
 * @property {number} confidence - 0-100
 * @property {string} rationale
 * @property {Object} plan
 * @property {Object[]} plan.channels
 * @property {string} plan.gating
 */

/**
 * @typedef {Object} PolicyCheck
 * @property {string} name
 * @property {"pass" | "fail"} result
 * @property {string} detail
 */

/**
 * @typedef {Object} GovernancePayload
 * @property {string} decision - "approved" | "needs_review" | "vetoed"
 * @property {string} reason
 * @property {PolicyCheck[]} checks
 * @property {boolean} requiresHumanReview
 */

/**
 * @typedef {Object} HumanReviewPayload
 * @property {"waiting" | "approved" | "rejected"} status
 * @property {string} recommendationSummary
 */

/**
 * @typedef {Object} ActionPayload
 * @property {string} system - "Meta" | "Walmart Connect" | "Tracking" | "Comms"
 * @property {string} title
 * @property {string} preview
 * @property {string} artifactId
 */

/**
 * @typedef {Object} SystemPayload
 * @property {string} message
 * @property {string} [company]
 */
