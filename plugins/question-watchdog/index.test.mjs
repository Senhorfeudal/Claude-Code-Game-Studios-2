import { test } from 'node:test'
import assert from 'node:assert/strict'
import { detectLanguage, formatQuestion } from './index.ts'

test('detectLanguage recognises the four supported languages', () => {
  assert.equal(detectLanguage('Qual opção você quer?'), 'pt')
  assert.equal(detectLanguage('Which option do you want?'), 'en')
  assert.equal(detectLanguage('¿Cuál opción quiere?'), 'es')
  assert.equal(detectLanguage('Quelle option voulez-vous ?'), 'fr')
})

test('detectLanguage defaults to Portuguese without a signal', () => {
  assert.equal(detectLanguage(''), 'pt')
  assert.equal(detectLanguage('xyz'), 'pt')
})

test('formatQuestion numbers the options and keeps descriptions', () => {
  const text = formatQuestion({
    questions: [{
      question: 'Qual engine?',
      header: 'Engine',
      options: [
        { label: 'Godot', description: 'GDScript' },
        { label: 'Unity' },
      ],
    }],
  })
  assert.match(text, /1\. Qual engine\?/)
  assert.match(text, /1\) Godot — GDScript/)
  assert.match(text, /2\) Unity/)
  assert.match(text, /Responda com o número da opção/)
})

test('formatQuestion honours an explicit prefix', () => {
  assert.equal(formatQuestion({ questions: [] }, 'Pergunta (card não exibido)'), 'Pergunta (card não exibido)')
  assert.equal(formatQuestion({}).split('\n')[0], 'Pergunta (card não exibido)')
})

test('formatQuestion renders an oc-ui_show card payload', () => {
  const text = formatQuestion({
    v: 1,
    id: 'question-card-engine-1',
    title: 'Escolha do engine',
    body: [
      { type: 'text', text: 'Qual engine usar neste projeto?' },
      { type: 'callout', tone: 'info', text: 'Considere o alvo: Android.' },
    ],
    ask: {
      kind: 'choice',
      options: [
        { id: 'web', label: 'Web', detail: 'Browser/Android, sem instalação local' },
        { id: 'godot', label: 'Godot 4', detail: 'GDScript/C#, 2D/3D' },
      ],
    },
  })
  assert.match(text, /Escolha do engine/)
  assert.match(text, /Qual engine usar neste projeto\?/)
  assert.match(text, /Considere o alvo: Android\./)
  assert.match(text, /1\) Web — Browser\/Android/)
  assert.match(text, /2\) Godot 4/)
  assert.match(text, /Responda com o número da opção/)
})

test('formatQuestion renders form fields and list bodies', () => {
  const text = formatQuestion({
    title: 'Dados do projeto',
    body: [{ type: 'list', items: [{ text: 'Qual é o nome?' }, { text: 'Você escolhe a engine' }] }],
    ask: {
      kind: 'form',
      fields: [
        { id: 'name', label: 'Nome', type: 'text' },
        {
          id: 'engine',
          label: 'Engine',
          type: 'select',
          options: [{ id: 'web', label: 'Web' }, { id: 'godot', label: 'Godot' }],
        },
      ],
    },
  })
  assert.match(text, /- Nome/)
  assert.match(text, /- Engine \(Web \/ Godot\)/)
  assert.match(text, /Responda no formato: campo: valor\./)
})
