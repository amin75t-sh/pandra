// Resolves extensionless relative imports in src/*.ts when tests run directly
// on Node (the app itself is bundled by Vite, which does this for it).
export async function resolve(specifier, context, nextResolve) {
  try {
    return await nextResolve(specifier, context)
  } catch (error) {
    if (
      error?.code === 'ERR_MODULE_NOT_FOUND' &&
      specifier.startsWith('.') &&
      !/\.[cm]?[jt]sx?$/.test(specifier)
    ) {
      return nextResolve(`${specifier}.ts`, context)
    }
    throw error
  }
}
