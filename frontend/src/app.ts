/**
 * 应用入口：启动时尝试静默登录，并通知页面何时可以开始请求接口。
 */

import { PropsWithChildren, useEffect } from 'react'
import Taro from '@tarojs/taro'
import { getToken, setToken, setCachedUser, loginByCode, resolveLogin } from './services/api'
import './app.scss'

function App({ children }: PropsWithChildren) {
  useEffect(() => {
    if (getToken()) {
      resolveLogin()
    } else {
      Taro.login({
        success: async (res) => {
          if (!res.code) { resolveLogin(); return }
          try {
            const data = await loginByCode(res.code)
            setToken(data.token)
            setCachedUser(data.user)
          } catch {
            // 登录失败不阻断使用：游客也能出题答题，只是没有历史记录和经验值。
          } finally {
            // 无论成败都要放行，否则等待登录的页面会一直卡住。
            resolveLogin()
          }
        },
        fail: () => resolveLogin(),
      })
    }
  }, [])

  return children
}

export default App
