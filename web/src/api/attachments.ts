import { errorFromResponse } from './http'
import type { Attachment } from '../types'

export async function uploadAttachment(
  token: string,
  file: File,
  signal?: AbortSignal,
): Promise<Attachment> {
  const form = new FormData()
  form.append('file', file, file.name)
  const response = await fetch('/api/attachments', {
    method: 'POST',
    headers: { Authorization: `Bearer ${token}` },
    body: form,
    signal,
  })
  if (!response.ok) throw await errorFromResponse(response)
  return (await response.json()) as Attachment
}
