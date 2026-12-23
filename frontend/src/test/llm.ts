/** Límites de datos del LLM tal como los devuelve `/llm/status`, para los mocks. */
export function llmData(policy: 'strict' | 'local' = 'strict') {
  const local = policy === 'local'
  return {
    policy,
    datasets_allowed_by_default: local,
    sample_rows: local ? 100 : 20,
    component_rows: local ? 200 : 50,
    example_values: local ? 5 : 0,
  }
}
