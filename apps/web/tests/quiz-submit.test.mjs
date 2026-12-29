import { afterEach, beforeEach, expect, mock, test } from 'bun:test'
import { Window } from 'happy-dom'

const win = new Window({ url: 'http://localhost/' })
Object.assign(globalThis, {
  window: win, document: win.document, IS_REACT_ACT_ENVIRONMENT: true,
  requestAnimationFrame: (run) => setTimeout(run, 0),
})
const { createElement, act } = await import('react')
const { createRoot } = await import('react-dom/client')

const track = mock()
const { AnalyticsEvent } = await import('../services/analytics/events.ts')
mock.module('@services/analytics', () => ({ AnalyticsEvent, useLHAnalytics: () => ({ track }) }))
mock.module('react-i18next', () => ({ useTranslation: () => ({ t: (key) => key }) }))
mock.module('next/dynamic', () => ({ default: () => () => null }))
const { QuizPlayer } = await import('../components/Objects/Editor/Extensions/Quiz/QuizPlayer.tsx')
const { normalizeQuestions, normalizeSettings } = await import('../components/Objects/Editor/Extensions/Quiz/quizModel.ts')

const question = (id, hasKey = true) => ({
  question_id: id, question: id, type: 'multiple_choice', response_type: 'single',
  answers: ['right', 'wrong'].map((answer) => ({ answer_id: `${id}-${answer}`, answer, correct: hasKey && answer === 'right' })),
})

let root
async function mount(questions, settings = {}) {
  root = createRoot(document.body)
  await act(async () => root.render(createElement(QuizPlayer, {
    questions: normalizeQuestions(questions), settings: normalizeSettings(settings),
    quizId: 'quiz_1', activityUuid: 'activity_1',
  })))
}
const click = (element) => act(async () => { element.click() })
const pick = (answer) => click(document.querySelector(`input[value="${answer}"]`))
const submitButtons = () => [...document.querySelectorAll('button')].filter((b) => b.textContent === 'editor.blocks.quiz_block.submit')

beforeEach(() => track.mockClear())
afterEach(async () => { await act(async () => root.unmount()) })

test('one Submit button, after the last question, on every screen size', async () => {
  await mount([question('q1'), question('q2')])
  expect(submitButtons()).toHaveLength(1)
  const [submit] = submitButtons()
  const last = [...document.querySelectorAll('fieldset')].at(-1)
  expect(last.compareDocumentPosition(submit) & win.Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  for (let el = submit; el && el !== document.body; el = el.parentElement) {
    expect(el.className).not.toMatch(/(^|[\s:])hidden(\s|$)/)
  }
})

test('submitting reports the score once', async () => {
  await mount([question('q1'), question('q2')])
  await pick('q1-right')
  await pick('q2-wrong')
  expect(track).not.toHaveBeenCalled()
  await click(submitButtons()[0])
  expect(track.mock.calls).toEqual([['quiz_block_submitted', {
    quiz_id: 'quiz_1', activity_uuid: 'activity_1', question_count: 2, correct_count: 1, score: 0.5, passed: false,
  }]])
  expect(submitButtons()[0].disabled).toBe(true)
})

test('each attempt is reported, and the pass mark decides whether it passed', async () => {
  await mount([question('q1'), question('q2')], { passMark: 50 })
  await pick('q1-wrong')
  await click(submitButtons()[0])
  await click(document.querySelector('[aria-label="editor.blocks.quiz_block.reset_answers"]'))
  await pick('q1-right')
  await click(submitButtons()[0])
  expect(track.mock.calls.map(([, props]) => [props.score, props.passed])).toEqual([[0, false], [0.5, true]])
})

test('a quiz without an answer key has no score', async () => {
  await mount([question('q1', false)])
  await pick('q1-right')
  await click(submitButtons()[0])
  expect(track.mock.calls[0][1]).toMatchObject({ correct_count: 0, score: null, passed: true })
})
