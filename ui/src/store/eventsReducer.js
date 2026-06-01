import { useState, useReducer, useEffect } from 'react'
import { BASE_URL } from '../config'

// Initial state
const initialState = {
  events: [],
  runs: {}, // keyed by runId
  activeRunId: null,
  running: false,
}

// Event types for reducer
const ActionTypes = {
  SET_RUNNING: 'SET_RUNNING',
  ADD_EVENT: 'ADD_EVENT',
  CLEAR_EVENTS: 'CLEAR_EVENTS',
  SET_ACTIVE_RUN: 'SET_ACTIVE_RUN',
}

// Reducer function
function eventsReducer(state, action) {
  switch (action.type) {
    case ActionTypes.SET_RUNNING: {
      return {
        ...state,
        running: action.payload,
      }
    }

    case ActionTypes.ADD_EVENT: {
      const { event } = action.payload
      const runId = event.runId || 'default'

      // Track events per run
      const runEvents = state.runs[runId]?.events || []
      const newEvents = [...runEvents, event]

      // Update active run if this is the first event with a runId
      const newActiveRunId = state.activeRunId || runId

      return {
        ...state,
        activeRunId: newActiveRunId,
        runs: {
          ...state.runs,
          [runId]: {
            ...state.runs[runId],
            events: newEvents,
            lastEventTs: event.ts,
          },
        },
        // Keep a flattened list for trace panel
        events: newEvents,
      }
    }

    case ActionTypes.CLEAR_EVENTS: {
      return {
        ...initialState,
        runs: {},
        events: [],
      }
    }

    case ActionTypes.SET_ACTIVE_RUN: {
      return {
        ...state,
        activeRunId: action.payload,
      }
    }

    default:
      return state
  }
}

// Hook for SSE connection and event management
export function useEventsStream() {
  const [state, dispatch] = useReducer(eventsReducer, initialState)
  const [connectionError, setConnectionError] = useState(null)
  const [runId, setRunId] = useState(null)

  // Open SSE connection bound to the active runId. The server creates the
  // event queue inside POST /run keyed by that runId, so the listener must
  // pass ?runId=... to receive its events.
  useEffect(() => {
    if (!runId) return

    const eventSource = new EventSource(`${BASE_URL}/events?runId=${runId}`)

    eventSource.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data)
        dispatch({ type: ActionTypes.ADD_EVENT, payload: { event: data } })
      } catch (err) {
        console.error('Failed to parse event:', err)
      }
    }

    eventSource.onerror = (err) => {
      console.error('SSE connection error:', err)
      setConnectionError('Connection lost')
      eventSource.close()
    }

    return () => {
      eventSource.close()
    }
  }, [runId])

  // Helper to start a new run
  const startRun = async (company, brief) => {
    try {
      dispatch({ type: ActionTypes.CLEAR_EVENTS })
      dispatch({ type: ActionTypes.SET_RUNNING, payload: true })

      const response = await fetch(`${BASE_URL}/run`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ company, brief }),
      })

      const data = await response.json()
      if (data.runId) {
        dispatch({ type: ActionTypes.SET_ACTIVE_RUN, payload: data.runId })
        setRunId(data.runId)
      }
      return data.runId
    } catch (err) {
      setConnectionError('Failed to start run')
      dispatch({ type: ActionTypes.SET_RUNNING, payload: false })
      throw err
    }
  }

  // Helper to approve/reject a pending review
  const approveRun = async (runId, decision) => {
    try {
      const response = await fetch(`${BASE_URL}/approve`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ runId, decision }),
      })
      return await response.json()
    } catch (err) {
      console.error('Failed to approve run:', err)
      throw err
    }
  }

  return {
    state,
    startRun,
    approveRun,
    connectionError,
  }
}

// Separate hook to access events by phase/agent
export function usePhaseData(phase) {
  const { state } = useEventsStream()
  return state.events.filter((e) => e.phase === phase)
}
