// Slim Monaco build for the assessment workspace.
//
// Instead of the all-in-one `monaco-editor` entry we compose the core editor + only the features a candidate needs.
// Anything that could touch the clipboard or give hidden help is simply NOT loaded:
//   no context menu, no command palette (it contains Copy/Paste), no drag-and-drop / drop-into-editor, no
//   copy-paste-as, no IntelliSense/autocomplete, no hover, no link opening, no inline completions.
// Syntax highlighting for ~80 languages is included; each language's tokenizer is its own lazy chunk, loaded only
// when that language is first shown. Only the small base editor worker is bundled (no TS/JSON/CSS/HTML services).
import * as monaco from 'monaco-editor/editor/editor.api.js'
import 'monaco-editor/editor/browser/coreCommands.js'
import 'monaco-editor/editor/browser/widget/codeEditor/codeEditorWidget.js'
import 'monaco-editor/editor/contrib/bracketMatching/browser/bracketMatching.js'
import 'monaco-editor/editor/contrib/comment/browser/comment.js'
import 'monaco-editor/editor/contrib/cursorUndo/browser/cursorUndo.js'
import 'monaco-editor/editor/contrib/find/browser/findController.js'
import 'monaco-editor/features/find/register.js'
import 'monaco-editor/editor/contrib/folding/browser/folding.js'
import 'monaco-editor/editor/contrib/indentation/browser/indentation.js'
import 'monaco-editor/editor/contrib/linesOperations/browser/linesOperations.js'
import 'monaco-editor/editor/contrib/multicursor/browser/multicursor.js'
import 'monaco-editor/editor/contrib/smartSelect/browser/smartSelect.js'
import 'monaco-editor/editor/contrib/tokenization/browser/tokenization.js'
import 'monaco-editor/editor/contrib/unicodeHighlighter/browser/unicodeHighlighter.js'
import 'monaco-editor/editor/contrib/wordHighlighter/browser/wordHighlighter.js'
import 'monaco-editor/editor/contrib/wordOperations/browser/wordOperations.js'
import 'monaco-editor/editor/contrib/wordPartOperations/browser/wordPartOperations.js'
import 'monaco-editor/editor/contrib/readOnlyMessage/browser/contribution.js'
import 'monaco-editor/editor/common/standaloneStrings.js'
import '../../../node_modules/monaco-editor/esm/vs/base/browser/ui/codicons/codicon/codicon.css' // CSS is not in the package's exports map
import '../../../node_modules/monaco-editor/esm/vs/base/browser/ui/codicons/codicon/codicon-modifiers.css' // CSS is not in the package's exports map
import 'monaco-editor/basic-languages/monaco.contribution.js'
import EditorWorker from 'monaco-editor/editor/editor.worker.js?worker'

self.MonacoEnvironment = { getWorker: () => new EditorWorker() }

// Brand themes (hex values mirror the CSS tokens in styles/index.css).
monaco.editor.defineTheme('aca-light', {
  base: 'vs',
  inherit: true,
  rules: [
    { token: 'comment', foreground: '8088a7', fontStyle: 'italic' },
    { token: 'keyword', foreground: '3c2cda' },
    { token: 'string', foreground: '0a7f8c' },
    { token: 'number', foreground: '9a6600' },
  ],
  colors: {
    'editor.background': '#fbfbfd',
    'editor.foreground': '#040d43',
    'editorLineNumber.foreground': '#9aa0c0',
    'editorLineNumber.activeForeground': '#3c2cda',
    'editor.lineHighlightBackground': '#3c2cda0d',
    'editor.selectionBackground': '#3c2cda30',
    'editorCursor.foreground': '#3c2cda',
    'editorIndentGuide.background1': '#e3e5f0',
    'editorWidget.background': '#ffffff',
    'editorWidget.border': '#cbd0e5',
  },
})
monaco.editor.defineTheme('aca-dark', {
  base: 'vs-dark',
  inherit: true,
  rules: [
    { token: 'comment', foreground: '7f88b8', fontStyle: 'italic' },
    { token: 'keyword', foreground: '9a93ff' },
    { token: 'string', foreground: '4fe3f0' },
    { token: 'number', foreground: 'f4cb4e' },
  ],
  colors: {
    'editor.background': '#040827',
    'editor.foreground': '#eef0ff',
    'editorLineNumber.foreground': '#5d6699',
    'editorLineNumber.activeForeground': '#b4bbe0',
    'editor.lineHighlightBackground': '#0b144580',
    'editor.selectionBackground': '#5446ee66',
    'editorCursor.foreground': '#9a93ff',
    'editorIndentGuide.background1': '#161f55',
    'editorWidget.background': '#0b1445',
    'editorWidget.border': '#29346f',
  },
})

const ALIASES = {
  js: 'javascript', node: 'javascript', nodejs: 'javascript', jsx: 'javascript', ts: 'typescript', tsx: 'typescript',
  py: 'python', python3: 'python', 'c++': 'cpp', cplusplus: 'cpp', 'c#': 'csharp', cs: 'csharp', golang: 'go',
  rb: 'ruby', rs: 'rust', kt: 'kotlin', sh: 'shell', bash: 'shell', zsh: 'shell', objc: 'objective-c',
  ps1: 'powershell', md: 'markdown', yml: 'yaml', text: 'plaintext', txt: 'plaintext',
}

/** Map any language name / alias / file name to a language Monaco can highlight (falls back to plain text). */
export function resolveLanguage(name, filename) {
  const langs = monaco.languages.getLanguages()
  const id = (name || '').trim().toLowerCase()
  const direct = ALIASES[id] || id
  if (langs.some((l) => l.id === direct)) return direct
  const byAlias = langs.find((l) => l.aliases?.some((a) => a.toLowerCase() === id))
  if (byAlias) return byAlias.id
  const ext = filename?.includes('.') ? `.${filename.split('.').pop().toLowerCase()}` : null
  const byExt = ext && langs.find((l) => l.extensions?.includes(ext))
  return byExt ? byExt.id : 'plaintext'
}

/** Number of languages the editor can highlight (excluding plain text). */
export function supportedLanguageCount() {
  return monaco.languages.getLanguages().filter((l) => l.id !== 'plaintext').length
}

export { monaco }
