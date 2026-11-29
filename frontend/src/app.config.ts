/**
 * 小程序全局配置: 页面注册、网络超时、导航栏、底部 tabBar.
 *
 * 页面路径写在这里才会被打包; 新增页面除了建目录, 必须回来登记, 否则 navigateTo 会报页面不存在.
 */

export default defineAppConfig({
  pages: [
    'pages/index/index',
    'pages/quiz/index',
    'pages/report/index',
    'pages/profile/index',
    'pages/knowledge/index',
  ],
  // 网络超时设置：全部拉到 600 秒: 出题/报告是长任务, 微信默认 60 秒会在后端还没返回时就断开
  networkTimeout: {
    request: 600000,
    connectSocket: 600000,
    uploadFile: 600000,
    downloadFile: 600000,
  },
  window: {
    backgroundTextStyle: 'light',
    navigationBarBackgroundColor: '#fff',
    navigationBarTitleText: 'AI 闯关学习',
    navigationBarTextStyle: 'black',
  },
  // 只有两个 tab: 知识库挂在"我的"下面做二级页, 避免底部栏过挤
  tabBar: {
    color: '#9b7d60',
    selectedColor: '#df5f1f',
    backgroundColor: '#fffbf8',
    borderStyle: 'white',
    list: [
      {
        pagePath: 'pages/index/index',
        text: '闯关',
        iconPath: 'assets/tab-home.png',
        selectedIconPath: 'assets/tab-home-active.png',
      },
      {
        pagePath: 'pages/profile/index',
        text: '我的',
        iconPath: 'assets/tab-me.png',
        selectedIconPath: 'assets/tab-me-active.png',
      },
    ],
  },
})
