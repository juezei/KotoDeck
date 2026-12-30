// Shared by the library and gallery, including requests after leaving the library.
export const coverLayout = { portrait: false }

export function coverSearchBody(payload: object) {
  return JSON.stringify(coverLayout.portrait ? { ...payload, cover_portrait: true } : payload)
}
