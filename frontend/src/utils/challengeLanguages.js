/** Challenge / candidate programming languages. */

export const CHALLENGE_LANGUAGES = [
  { id: 'python', label: 'Python', short: 'Python' },
  { id: 'javascript', label: 'JavaScript', short: 'JavaScript' },
  { id: 'java', label: 'Java', short: 'Java' },
  { id: 'any', label: 'Any (candidate chooses Python / JavaScript / Java)', short: 'Any' },
]

export function languageLabel(id, { short = false } = {}) {
  const row = CHALLENGE_LANGUAGES.find((x) => x.id === id)
  if (!row) return id || '—'
  return short ? row.short : row.label
}

/**
 * Language used for top-level authored code when challenge.language is `any`.
 * Backend also stores javascript + java variants; candidates switch among them.
 */
export function authoringLanguage(challengeLanguage) {
  return challengeLanguage === 'any' ? 'python' : challengeLanguage || 'python'
}

export function starterStub(language, entrypoint = 'solve') {
  const lang = authoringLanguage(language)
  const name = (entrypoint || 'solve').trim() || 'solve'
  if (lang === 'javascript') {
    return `function ${name}(...args) {\n  // TODO\n  return null;\n}\n\nmodule.exports = { ${name} };\n`
  }
  if (lang === 'java') {
    return (
      'import java.util.*;\n\n' +
      'public class Solution {\n' +
      `    public static Object ${name}(Object... args) {\n` +
      '        // TODO\n' +
      '        return null;\n' +
      '    }\n' +
      '}\n'
    )
  }
  return `def ${name}(*args):\n    # TODO\n    pass\n`
}
