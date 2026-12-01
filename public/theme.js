// External, synchronous bootstrap preserves first-paint appearance under CSP.
(() => {
  let saved
  try { saved = localStorage.getItem('governed-answers-theme') } catch {}
  const theme = saved === 'light' || saved === 'dark' ? saved
    : window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
  document.documentElement.dataset.theme = theme
  document.documentElement.style.colorScheme = theme
  document.querySelector('meta[name="theme-color"]').content = theme === 'dark' ? '#171a1e' : '#f7f9fa'
})()
