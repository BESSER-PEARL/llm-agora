import openai from '../llm_agora/data/openai-models.json'
import anthropic from '../llm_agora/data/anthropic-models.json'
import type { Model, Provider } from './run'

export function hasModelCatalog(provider: Provider): boolean {
  return provider === 'openai' || provider === 'anthropic'
}

export function catalogModels(provider: Provider): Model[] | null {
  const catalog = provider === 'openai' ? openai : provider === 'anthropic' ? anthropic : null
  return catalog?.models.map(({ id, name }) => ({ id: `${provider}:${id}`, provider, model: id, name })) ?? null
}
