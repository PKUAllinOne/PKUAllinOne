import { useEffect, useRef, useState } from 'react'
import { login, register } from '../api/auth'
import { ApiError } from '../api/http'
import type { AuthResponse } from '../types'
import {
  IconArrowRight,
  IconBook,
  IconCap,
  IconDatabase,
  IconEye,
  IconEyeOff,
  IconLock,
  IconSearch,
  IconShield,
  IconUser,
} from './icons'

export type AuthMode = 'login' | 'register'

interface Props {
  mode: AuthMode
  onModeChange: (mode: AuthMode) => void
  onAuthenticated: (result: AuthResponse) => void
}

export default function AuthPage({ mode, onModeChange, onAuthenticated }: Props) {
  const [account, setAccount] = useState('')
  const [password, setPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const requestRef = useRef<AbortController | null>(null)
  const isRegister = mode === 'register'

  useEffect(() => {
    setPassword('')
    setConfirmPassword('')
    setError('')
    setBusy(false)
    return () => {
      requestRef.current?.abort()
      requestRef.current = null
    }
  }, [mode])

  const submit = async (event: React.FormEvent) => {
    event.preventDefault()
    if (busy || requestRef.current) return
    const normalizedAccount = account.trim()
    if (!normalizedAccount) {
      setError('请输入账号')
      return
    }
    if (password.length < 8) {
      setError('密码至少 8 位')
      return
    }
    if (isRegister && password !== confirmPassword) {
      setError('两次输入的密码不一致')
      return
    }
    const controller = new AbortController()
    requestRef.current = controller
    const active = () => requestRef.current === controller && !controller.signal.aborted
    setBusy(true)
    setError('')
    try {
      const result = isRegister
        ? await register(normalizedAccount, password, controller.signal)
        : await login(normalizedAccount, password, controller.signal)
      if (active()) onAuthenticated(result)
    } catch (reason) {
      if (active()) setError(reason instanceof ApiError ? reason.message : '服务暂时不可用，请稍后重试')
    } finally {
      if (active()) {
        requestRef.current = null
        setBusy(false)
      }
    }
  }

  return (
    <div className="auth-shell flex min-h-full bg-[#f8f5f2]">
      <section className="auth-brand-surface relative flex w-[56%] flex-col overflow-hidden px-10 py-9 text-white max-lg:w-[48%] max-md:hidden">
        <div className="relative z-10 flex items-center gap-3">
          <span className="flex h-11 w-11 items-center justify-center rounded-[14px] bg-white/12 ring-1 ring-white/20">
            <IconCap className="h-6 w-6" />
          </span>
          <span>
            <span className="block text-[17px] font-bold">北大百事通</span>
            <span className="mt-0.5 block text-[10.5px] text-white/60">PKUAllinOne</span>
          </span>
        </div>

        <div className="relative z-10 my-auto max-w-[600px] py-12">
          <div className="mb-5 flex items-center gap-2 text-[11px] font-semibold text-[#e9bdb7]">
            <span className="h-px w-8 bg-[#c77b76]" />
            校园知识问答，从一句话开始
          </div>
          <h1 className="font-display text-[42px] font-bold leading-[1.3] text-white max-xl:text-[36px]">
            把校园信息，
            <br />
            问成一句话。
          </h1>
          <p className="mt-5 max-w-[520px] text-[14px] leading-7 text-white/68">
            基于校内知识库检索回答。每一次思考、检索和引用过程都清晰可见，没有依据时会明确拒答。
          </p>

          <div className="mt-9 grid max-w-[540px] grid-cols-3 gap-2.5">
            {[
              [IconSearch, '知识库检索'],
              [IconShield, '来源可核对'],
              [IconBook, '多轮可追溯'],
            ].map(([Icon, label]) => (
              <div key={String(label)} className="rounded-xl border border-white/12 bg-white/[0.07] px-3 py-3">
                <Icon className="h-4 w-4 text-[#e8b4ae]" />
                <span className="mt-2 block text-[10.5px] font-medium text-white/78">{String(label)}</span>
              </div>
            ))}
          </div>

          <div className="mt-8 max-w-[540px] rounded-2xl border border-white/12 bg-[#351114]/55 p-4 shadow-2xl backdrop-blur-sm">
            <div className="flex items-center gap-2 text-[10px] text-white/55">
              <span className="relative flex h-2 w-2">
                <span className="absolute inset-0 animate-ping rounded-full bg-[#e6a49e]/50" />
                <span className="relative h-2 w-2 rounded-full bg-[#e6a49e]" />
              </span>
              正在搜索知识库
              <span className="ml-auto rounded-full border border-white/12 px-2 py-0.5 text-[8.5px]">ReAct</span>
            </div>
            <div className="mt-3 flex items-start gap-2.5 text-[11px] leading-5 text-white/68">
              <IconDatabase className="mt-0.5 h-3.5 w-3.5 flex-shrink-0 text-[#d8a39d]" />
              <span>已找到 2 条教务通知，正在核对办理时间和适用对象。</span>
            </div>
          </div>
        </div>

        <div className="relative z-10 flex items-center justify-between text-[9.5px] text-white/38">
          <span>PKUAllinOne · 2026 软件工程课程实践</span>
          <span>答案有据，过程可见</span>
        </div>
      </section>

      <section className="relative flex min-w-0 flex-1 items-center justify-center px-6 py-10 max-md:px-4">
        <div className="auth-form-enter w-full max-w-[420px]">
          <div className="mb-8 flex items-center gap-3 md:hidden">
            <span className="flex h-11 w-11 items-center justify-center rounded-[14px] bg-maroon text-white shadow-[0_10px_25px_rgba(140,21,21,0.2)]">
              <IconCap className="h-6 w-6" />
            </span>
            <span>
              <span className="block text-[16px] font-bold text-ink">北大百事通</span>
              <span className="block text-[10px] text-ink-3">校园知识问答助手</span>
            </span>
          </div>

          <div className="mb-7">
            <span className="text-[10.5px] font-semibold text-maroon">PKUALLINONE ACCOUNT</span>
            <h2 className="mt-2 text-[28px] font-bold text-ink">{isRegister ? '创建账号' : '欢迎回来'}</h2>
            <p className="mt-2 text-[12.5px] leading-5 text-ink-2">
              {isRegister ? '注册后即可保存会话、追问上下文并随时恢复历史。' : '登录后继续你的校园知识问答与历史会话。'}
            </p>
          </div>

          <div className="mb-6 grid grid-cols-2 rounded-xl border border-[#e4ded9] bg-[#f1ece8] p-1">
            {(['login', 'register'] as const).map((item) => (
              <button
                key={item}
                type="button"
                onClick={() => onModeChange(item)}
                className={`h-9 rounded-lg text-[12px] font-semibold transition-all ${
                  mode === item ? 'bg-white text-ink shadow-sm' : 'text-ink-3 hover:text-ink-2'
                }`}
              >
                {item === 'login' ? '登录' : '注册'}
              </button>
            ))}
          </div>

          <form onSubmit={submit} className="space-y-4">
            <label className="block">
              <span className="mb-1.5 block text-[11px] font-medium text-ink-2">账号</span>
              <span className="flex h-12 items-center gap-2.5 rounded-xl border border-[#ddd7d2] bg-white px-3.5 transition-all focus-within:border-[#cba5a0] focus-within:ring-4 focus-within:ring-maroon/5">
                <IconUser className="h-4 w-4 text-ink-3" />
                <input
                  value={account}
                  onChange={(event) => setAccount(event.target.value)}
                  autoComplete="username"
                  autoFocus
                  placeholder="请输入账号"
                  className="min-w-0 flex-1 bg-transparent text-[13.5px] text-ink outline-none placeholder:text-[#b8b0ac]"
                />
              </span>
            </label>

            <label className="block">
              <span className="mb-1.5 block text-[11px] font-medium text-ink-2">密码</span>
              <span className="flex h-12 items-center gap-2.5 rounded-xl border border-[#ddd7d2] bg-white px-3.5 transition-all focus-within:border-[#cba5a0] focus-within:ring-4 focus-within:ring-maroon/5">
                <IconLock className="h-4 w-4 text-ink-3" />
                <input
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  type={showPassword ? 'text' : 'password'}
                  autoComplete={isRegister ? 'new-password' : 'current-password'}
                  placeholder="至少 8 位"
                  className="min-w-0 flex-1 bg-transparent text-[13.5px] text-ink outline-none placeholder:text-[#b8b0ac]"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((value) => !value)}
                  title={showPassword ? '隐藏密码' : '显示密码'}
                  className="flex h-7 w-7 items-center justify-center rounded-md text-ink-3 hover:bg-[#f1ece8] hover:text-ink-2"
                >
                  {showPassword ? <IconEyeOff className="h-3.5 w-3.5" /> : <IconEye className="h-3.5 w-3.5" />}
                </button>
              </span>
            </label>

            {isRegister && (
              <label className="block">
                <span className="mb-1.5 block text-[11px] font-medium text-ink-2">确认密码</span>
                <span className="flex h-12 items-center gap-2.5 rounded-xl border border-[#ddd7d2] bg-white px-3.5 transition-all focus-within:border-[#cba5a0] focus-within:ring-4 focus-within:ring-maroon/5">
                  <IconLock className="h-4 w-4 text-ink-3" />
                  <input
                    value={confirmPassword}
                    onChange={(event) => setConfirmPassword(event.target.value)}
                    type={showPassword ? 'text' : 'password'}
                    autoComplete="new-password"
                    placeholder="再次输入密码"
                    className="min-w-0 flex-1 bg-transparent text-[13.5px] text-ink outline-none placeholder:text-[#b8b0ac]"
                  />
                </span>
              </label>
            )}

            {error && (
              <div role="alert" className="rounded-lg border border-[#edd0cc] bg-[#fdf3f1] px-3 py-2.5 text-[11.5px] text-[#a33e35]">
                {error}
              </div>
            )}

            <button
              type="submit"
              disabled={busy}
              className="mt-1 flex h-12 w-full items-center justify-center gap-2 rounded-xl bg-maroon text-[13.5px] font-semibold text-white shadow-[0_10px_24px_rgba(140,21,21,0.18)] transition-all hover:-translate-y-0.5 hover:bg-maroon-dark disabled:cursor-wait disabled:opacity-60"
            >
              {busy ? (
                <span className="h-4 w-4 animate-spin rounded-full border-2 border-white/35 border-t-white" />
              ) : (
                <>
                  {isRegister ? '创建账号' : '登录'}
                  <IconArrowRight className="h-4 w-4" />
                </>
              )}
            </button>
          </form>

          <p className="mt-6 text-center text-[11px] text-ink-3">
            {isRegister ? '已经有账号？' : '还没有账号？'}
            <button
              type="button"
              onClick={() => onModeChange(isRegister ? 'login' : 'register')}
              className="ml-1 font-semibold text-maroon hover:underline"
            >
              {isRegister ? '返回登录' : '立即注册'}
            </button>
          </p>
          <p className="mt-5 text-center text-[9.5px] leading-4 text-[#b0a8a4]">
            账号和密码仅用于本系统身份验证，请勿使用校园统一身份认证密码。
          </p>
        </div>
      </section>
    </div>
  )
}
