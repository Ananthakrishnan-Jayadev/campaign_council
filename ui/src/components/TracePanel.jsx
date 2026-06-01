import React, { useEffect } from 'react'
import { motion } from 'framer-motion'
import { Terminal } from 'lucide-react'

// TracePanel: monospace event feed, always visible
export function TracePanel({ events }) {
  const containerRef = React.useRef(null)

  // Auto-scroll to bottom
  React.useEffect(() => {
    if (containerRef.current) {
      containerRef.current.scrollTop = containerRef.current.scrollHeight
    }
  }, [events])

  return (
    <div className="fixed bottom-4 right-4 z-50 w-96 h-64 bg-base-card/95 border border-base-border rounded-lg shadow-2xl flex flex-col overflow-hidden backdrop-blur-sm">
      <div className="bg-base-dark px-4 py-2 border-b border-base-border flex items-center gap-2">
        <Terminal className="w-4 h-4 text-indigo-400" />
        <span className="text-xs font-semibold text-base-textMuted uppercase tracking-wider">
          Event Trace
        </span>
      </div>
      <div
        ref={containerRef}
        className="flex-1 overflow-y-auto p-3 space-y-1 font-mono text-xs"
      >
        {events.length === 0 ? (
          <div className="text-base-textMuted italic opacity-50 h-full flex items-center justify-center">
            Waiting for events...
          </div>
        ) : (
          events.map((event, i) => (
            <motion.div
              key={event.eventId}
              initial={{ opacity: 0, x: 20 }}
              animate={{ opacity: 1, x: 0 }}
              transition={{ duration: 0.2 }}
              className="flex gap-2 hover:bg-base-border/50 px-2 py-1 rounded"
            >
              <span className="text-base-textMuted whitespace-nowrap">
                {event.phase}:{event.agentName}
              </span>
              <span className="text-indigo-400">{event.status}</span>
              {event.payload && Object.keys(event.payload).length > 0 && (
                <span className="text-base-textMuted truncate">
                  {JSON.stringify(event.payload).slice(0, 60)}
                </span>
              )}
            </motion.div>
          ))
        )}
      </div>
    </div>
  )
}
