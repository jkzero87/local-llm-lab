import { clientBundle } from '/home/jkzero/deepseek-harness/packages/client/tsdown.client.ts'

const base = clientBundle(import.meta.dirname, ['lib/index.js'])

export default (inlineConfig: { env?: { DSH_BUILD_FACE?: string } }) =>
  base(inlineConfig)
    .filter(config => config.name === 'dsh-tablero/client')
    .map(config => ({ ...config, entry: { client: 'client/index.ts' } }))
