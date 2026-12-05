import { test } from 'node:test'
import assert from 'node:assert/strict'
import { sanitizeSchemas } from './index.ts'

test('drops top-level composition keywords but keeps object properties', () => {
  const event = {
    tools: {
      card: {
        input: {
          type: 'object',
          properties: { title: { type: 'string' } },
          not: { type: 'null' },
        },
      },
    },
  }
  assert.equal(sanitizeSchemas(event), 1)
  assert.equal(event.tools.card.input.not, undefined)
  assert.deepEqual(event.tools.card.input.properties, { title: { type: 'string' } })
  assert.equal(event.tools.card.input.type, 'object')
})

test('drops a tool whose schema lives entirely in a union', () => {
  const event = { tools: { bad: { input: { oneOf: [{ type: 'string' }] } } } }
  assert.equal(sanitizeSchemas(event), 1)
  assert.equal(event.tools.bad, undefined)
})

test('ignores events without tools', () => {
  assert.equal(sanitizeSchemas({}), 0)
  assert.equal(sanitizeSchemas(null), 0)
  assert.equal(sanitizeSchemas({ tools: {} }), 0)
})
