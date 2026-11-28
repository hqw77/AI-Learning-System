import type { UserConfigExport } from '@tarojs/cli'

export default {
  logger: {
    quiet: false,
    stats: true,
  },
  defineConstants: {
    // 默认连本地 8000 端口；如需换端口/地址，构建前设置环境变量 TARO_APP_API_BASE，
    // 例如：TARO_APP_API_BASE=http://127.0.0.1:8010/api/v1 npm run dev:weapp
    // 注意用 127.0.0.1 而不是 localhost：Windows 上 localhost 会优先解析到 IPv6 的 ::1，
    // 而后端只监听 IPv4 时会导致 request:fail connection refused。
    API_BASE_URL: JSON.stringify(
      process.env.TARO_APP_API_BASE || 'http://127.0.0.1:8000/api/v1',
    ),
  },
  mini: {},
  h5: {},
} satisfies UserConfigExport<'webpack5'>
