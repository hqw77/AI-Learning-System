import type { UserConfigExport } from '@tarojs/cli'

export default {
  defineConstants: {
    // 部署前替换成自己的后端域名（需在小程序后台配置为 request 合法域名）
    API_BASE_URL: '"https://your-api-domain.com/api/v1"',
  },
  mini: {},
  h5: {},
} satisfies UserConfigExport<'webpack5'>
