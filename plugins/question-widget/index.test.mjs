import { test } from 'node:test'
import assert from 'node:assert/strict'
import { deadlineFor, formFields, formTitle, formatAnswers, WIDGET_MARK } from './index.ts'

const questions = [
  {
    header: 'Engine',
    question: 'Qual engine usar?',
    options: [
      { label: 'Web', description: 'Browser' },
      { label: 'Godot 4', description: 'GDScript' },
    ],
  },
  { header: 'Nome', question: 'Como se chama o jogo?' },
]

test('formFields builds a single-choice string field with options', () => {
  const [engine] = formFields(questions)
  assert.equal(engine.key, 'q1')
  assert.equal(engine.type, 'string')
  assert.equal(engine.title, 'Engine')
  assert.equal(engine.description, 'Qual engine usar?')
  assert.equal(engine.custom, true)
  assert.equal(engine.options.length, 2)
  assert.deepEqual(engine.options[0], { value: 'opt1', label: 'Web', description: 'Browser' })
})

test('formFields keeps free-text questions as plain string fields', () => {
  const [, name] = formFields(questions)
  assert.equal(name.type, 'string')
  assert.equal(name.options, undefined)
  assert.equal(name.title, 'Nome')
})

test('formFields uses multiselect only for multiple questions with options', () => {
  const [multi] = formFields([
    { header: 'Alvos', question: 'Quais?', multiple: true, options: [{ label: 'A' }, { label: 'B' }] },
  ])
  assert.equal(multi.type, 'multiselect')
  assert.equal(multi.options.length, 2)
  const [noOptions] = formFields([{ header: 'Livre', question: 'Texto?', multiple: true }])
  assert.equal(noOptions.type, 'string')
})

test('formatAnswers maps option values back to the labels the user saw', () => {
  const fields = formFields(questions)
  const text = formatAnswers(questions, fields, { q1: 'opt2', q2: 'Meu jogo' })
  assert.match(text, /1\. Engine: Godot 4/)
  assert.match(text, /2\. Nome: Meu jogo/)
})

test('formTitle marks the widget as the repo one', () => {
  assert.equal(formTitle([questions[0]]), `${WIDGET_MARK} Engine`)
  assert.equal(formTitle(questions), `${WIDGET_MARK} Perguntas`)
})

test('formatAnswers joins multiple selections and marks empty answers', () => {
  const multi = [{ header: 'Alvos', question: 'Quais?', multiple: true, options: [{ label: 'A' }, { label: 'B' }] }]
  const fields = formFields(multi)
  assert.match(formatAnswers(multi, fields, { q1: ['opt1', 'opt2'] }), /Alvos: A, B/)
  assert.match(formatAnswers(multi, fields, { q1: [] }), /\(sem resposta\)/)
})

test('deadlineFor has no deadline unless a positive timeout is set', () => {
  assert.equal(deadlineFor(0, 1000), Number.POSITIVE_INFINITY)
  assert.equal(deadlineFor(-5, 1000), Number.POSITIVE_INFINITY)
  assert.equal(deadlineFor(Number.NaN, 1000), Number.POSITIVE_INFINITY)
  assert.equal(deadlineFor(60000, 1000), 61000)
})
