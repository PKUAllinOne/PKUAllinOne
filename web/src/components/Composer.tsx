import { useEffect, useRef, useState, type ClipboardEvent } from 'react'
import { uploadAttachment } from '../api/attachments'
import { ApiError } from '../api/http'
import type { Attachment } from '../types'
import { IconImage, IconPaperclip, IconSend, IconShield, IconStop, IconX } from './icons'

const ACCEPTED_IMAGES = new Set(['image/jpeg', 'image/png', 'image/gif', 'image/webp'])
const MAX_ATTACHMENTS = 8

function uploadFailureLabel(code?: string): string {
  if (code === 'attachment_too_large') return '图片过大'
  if (code === 'unsupported_media_type') return '格式不支持'
  return '上传失败'
}

interface Props {
  token: string
  busy: boolean
  disabled?: boolean
  onSend: (text: string, attachments: Attachment[]) => void
  onStop: () => void
}

export default function Composer({ token, busy, disabled = false, onSend, onStop }: Props) {
  const [value, setValue] = useState('')
  const [attachments, setAttachments] = useState<Attachment[]>([])
  const [attachmentError, setAttachmentError] = useState('')
  const taRef = useRef<HTMLTextAreaElement>(null)
  const fileRef = useRef<HTMLInputElement>(null)
  const uploading = attachments.some((attachment) => attachment.uploading)
  const readyAttachments = attachments.filter(
    (attachment) => !attachment.uploading && !attachment.localError && !attachment.expired,
  )

  useEffect(() => {
    const textarea = taRef.current
    if (!textarea) return
    textarea.style.height = 'auto'
    textarea.style.height = Math.min(textarea.scrollHeight, 140) + 'px'
  }, [value])

  const addFiles = async (files: File[]) => {
    setAttachmentError('')
    const images = files.filter((file) => ACCEPTED_IMAGES.has(file.type))
    if (images.length !== files.length) {
      setAttachmentError('仅支持 JPEG、PNG、GIF 或 WebP 图片')
    }
    if (!images.length) return
    const room = MAX_ATTACHMENTS - attachments.length
    if (room <= 0) {
      setAttachmentError(`单条消息最多 ${MAX_ATTACHMENTS} 张图片`)
      return
    }
    const accepted = images.slice(0, room)
    if (images.length > room) setAttachmentError(`单条消息最多 ${MAX_ATTACHMENTS} 张图片`)

    const pending = accepted.map((file) => ({
      id: `local-${crypto.randomUUID?.() ?? `${Date.now()}-${Math.random()}`}`,
      filename: file.name,
      mime: file.type as Attachment['mime'],
      size: file.size,
      created_at: new Date().toISOString(),
      expires_at: new Date(Date.now() + 24 * 60 * 60 * 1000).toISOString(),
      expired: false,
      previewUrl: URL.createObjectURL(file),
      uploading: true,
    }))
    setAttachments((current) => [...current, ...pending])

    for (let index = 0; index < accepted.length; index++) {
      const file = accepted[index]
      const local = pending[index]
      try {
        const uploaded = await uploadAttachment(token, file)
        setAttachments((current) => current.map((attachment) => attachment.id === local.id
          ? { ...uploaded, previewUrl: local.previewUrl }
          : attachment))
      } catch (error) {
        const message = error instanceof ApiError ? error.message : '图片上传失败，请重试'
        setAttachments((current) => current.map((attachment) => attachment.id === local.id
          ? {
              ...attachment,
              uploading: false,
              localError: message,
              localErrorCode: error instanceof ApiError ? error.code : 'upload_failed',
            }
          : attachment))
        setAttachmentError(message)
      }
    }
  }

  const removeAttachment = (attachment: Attachment) => {
    if (attachment.previewUrl) URL.revokeObjectURL(attachment.previewUrl)
    setAttachments((current) => current.filter((item) => item.id !== attachment.id))
    setAttachmentError('')
  }

  const send = () => {
    const question = value.trim()
    if (!question || busy || disabled || uploading) return
    onSend(question, readyAttachments)
    setValue('')
    setAttachments([])
    setAttachmentError('')
  }

  const onPaste = (event: ClipboardEvent<HTMLTextAreaElement>) => {
    const files = Array.from(event.clipboardData.files)
    if (files.some((file) => ACCEPTED_IMAGES.has(file.type))) {
      event.preventDefault()
      void addFiles(files)
    }
  }

  return (
    <div className="flex-shrink-0 px-6 pb-3 pt-2 max-md:px-4 max-md:pb-[max(12px,env(safe-area-inset-bottom))]">
      <div className="mx-auto max-w-[860px] rounded-[22px] border border-[#ddd9d6] bg-white p-2.5 shadow-[0_12px_40px_rgba(43,32,30,0.09)] transition-all focus-within:border-[#ccaaa5] focus-within:shadow-[0_14px_44px_rgba(82,35,32,0.12)]">
        {attachments.length > 0 && (
          <div className="mb-2 flex gap-2 overflow-x-auto px-1 pb-1">
            {attachments.map((attachment) => (
              <div key={attachment.id} className="group relative h-[66px] w-[76px] flex-shrink-0 overflow-hidden rounded-xl border border-[#e2dcd8] bg-[#f3efec]">
                {attachment.previewUrl ? (
                  <img src={attachment.previewUrl} alt={attachment.filename ?? '上传图片'} className="h-full w-full object-cover" />
                ) : (
                  <div className="flex h-full w-full items-center justify-center text-ink-3">
                    <IconImage className="h-5 w-5" />
                  </div>
                )}
                {attachment.uploading && <div className="absolute inset-0 flex items-center justify-center bg-black/42"><span className="h-4 w-4 animate-spin rounded-full border-2 border-white/35 border-t-white" /></div>}
                {attachment.localError && (
                  <div className="absolute inset-0 flex items-center justify-center bg-[#8c2c25]/80 px-1 text-center text-[8px] text-white">
                    {uploadFailureLabel(attachment.localErrorCode)}
                  </div>
                )}
                <button
                  onClick={() => removeAttachment(attachment)}
                  title="移除图片"
                  className="absolute right-1 top-1 flex h-5 w-5 items-center justify-center rounded-full bg-black/55 text-white opacity-0 transition-opacity group-hover:opacity-100"
                >
                  <IconX className="h-3 w-3" />
                </button>
                <span className="absolute inset-x-0 bottom-0 truncate bg-black/45 px-1 py-0.5 text-[7.5px] text-white">
                  {attachment.filename ?? '图片'}
                </span>
              </div>
            ))}
          </div>
        )}

        <textarea
          ref={taRef}
          rows={1}
          value={value}
          onChange={(event) => setValue(event.target.value)}
          onPaste={onPaste}
          disabled={disabled}
          onKeyDown={(event) => {
            if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault()
              send()
            }
          }}
          placeholder={attachments.length ? '补充问题，然后按 Enter 发送…' : '向北大百事通提问，也可以粘贴图片…'}
          className="block max-h-[140px] min-h-[48px] w-full resize-none bg-transparent px-2.5 pt-2 text-[14.5px] leading-[1.7] text-ink outline-none placeholder:text-[#aaa3a0]"
        />

        {(attachmentError || attachments.some((attachment) => attachment.localError)) && (
          <div className="mx-1 mb-1 rounded-lg bg-[#fdf2f0] px-2.5 py-1.5 text-[9.5px] leading-4 text-[#9b3a32]">
            {attachmentError || attachments.find((attachment) => attachment.localError)?.localError}
          </div>
        )}

        <div className="mt-1 flex items-end gap-2 px-1">
          <input
            ref={fileRef}
            type="file"
            multiple
            accept="image/jpeg,image/png,image/gif,image/webp"
            className="hidden"
            onChange={(event) => {
              const input = event.currentTarget
              const files = Array.from(input.files ?? [])
              void addFiles(files).finally(() => {
                input.value = ''
              })
            }}
          />
          <button
            type="button"
            data-action="choose-image"
            onClick={() => fileRef.current?.click()}
            disabled={disabled || attachments.length >= MAX_ATTACHMENTS}
            title="选择图片"
            className="mb-0.5 flex h-8 w-8 items-center justify-center rounded-lg text-ink-3 transition-colors hover:bg-[#f2eeeb] hover:text-maroon disabled:opacity-35"
          >
            <IconPaperclip className="h-4 w-4" />
          </button>
          <span className="mb-1 flex items-center gap-1.5 text-[10.5px] text-ink-3">
            <IconShield className="h-3.5 w-3.5" />
            知识库问答
          </span>
          <span className="mb-1 ml-auto hidden text-[10.5px] text-ink-3 sm:block">
            <kbd className="rounded border border-line bg-[#faf8f7] px-1.5 py-0.5 text-[9px]">Enter</kbd> 发送
            <span className="px-1.5 text-[#cbc5c2]">·</span>
            <kbd className="rounded border border-line bg-[#faf8f7] px-1.5 py-0.5 text-[9px]">Shift + Enter</kbd>{' '}
            换行
          </span>
          <button
            data-action={busy ? 'stop-generation' : 'send-message'}
            onClick={busy ? onStop : send}
            disabled={!busy && (disabled || uploading || !value.trim())}
            title={busy ? '停止生成' : uploading ? '图片上传中' : '发送问题'}
            aria-label={busy ? '停止生成' : '发送问题'}
            className={`ml-auto flex h-10 w-10 items-center justify-center rounded-full text-white transition-all focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-maroon disabled:cursor-not-allowed disabled:bg-[#d8d4d4] ${
              busy
                ? 'bg-ink hover:bg-[#3b3f45]'
                : 'bg-maroon shadow-[0_6px_16px_rgba(140,21,21,0.2)] hover:-translate-y-0.5 hover:bg-maroon-dark'
            }`}
          >
            {busy ? <IconStop className="h-4 w-4" /> : <IconSend className="h-4 w-4" />}
          </button>
        </div>
      </div>
      <div className="pb-1 pt-2 text-center text-[10.5px] text-ink-3">
        最多 8 张图片 · 支持粘贴或选择文件 · 回答仅供参考
      </div>
    </div>
  )
}
