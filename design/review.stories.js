const choices = {
  review: '待评与图像导航', preference: '偏好 2 · 已记录并前进', reason: '偏好 2 · 补充原因',
  dimensions: '维度评分', details: '详情', queue: '队列', settings: '筛选与设置', empty: '空筛选',
  album: '原图和方裁', picks: '选用方裁与原图', folded: '已折叠 · 可撤销', crop: '手动方裁 · 移动与缩放',
};

function story(state) {
  return { name: choices[state], args: { state } };
}

export default {
  title: '评审台/交互状态',
  parameters: { layout: 'fullscreen' },
  args: { theme: 'light', viewport: 'desktop' },
  argTypes: {
    state: { name: '组件状态', control: { type: 'select', labels: choices }, options: Object.keys(choices) },
    theme: { name: '外观', control: { type: 'radio', labels: { light: '浅色', dark: '深色' } }, options: ['light', 'dark'] },
    viewport: { name: '视口宽度', control: { type: 'radio', labels: { desktop: '随窗口', phone: '390 像素' } }, options: ['desktop', 'phone'] },
  },
  render: ({ state, theme, viewport }) => {
    const origin = 'http://127.0.0.1:8769';
    const current = document.querySelector('#storybook-root > iframe');
    if (current?.dataset.story === state) {
      current.dataset.theme = theme;
      current.dataset.viewport = viewport;
      current.contentWindow.postMessage({ theme, viewport }, origin);
      return current;
    }
    const frame = document.createElement('iframe');
    frame.dataset.story = state;
    frame.dataset.theme = theme;
    frame.dataset.viewport = viewport;
    const url = new URL('/design/', origin);
    url.search = new URLSearchParams({ story: state, theme, viewport, embed: '1' });
    frame.addEventListener('load', () => {
      frame.contentWindow.postMessage({ theme: frame.dataset.theme, viewport: frame.dataset.viewport }, origin);
    });
    frame.src = url.href;
    frame.title = choices[state];
    frame.style.cssText = 'display:block; width:100%; height:100dvh; border:0';
    return frame;
  },
};

export const Review = story('review');
export const Preference = story('preference');
export const Reason = story('reason');
export const Dimensions = story('dimensions');
export const Details = story('details');
export const Queue = story('queue');
export const Settings = story('settings');
export const Empty = story('empty');
export const Album = story('album');
export const Picks = story('picks');
export const Folded = story('folded');
export const Crop = story('crop');
