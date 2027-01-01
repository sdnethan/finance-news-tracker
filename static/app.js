const $ = selector => document.querySelector(selector)
const form = $('form')
const detail = $('#detail')
let page = 1
let mode = currentMode()
let params = new URLSearchParams()
let currentRequest = 0
let statusKey = null

function node(tag, text, style = '') {
  const el = document.createElement(tag)
  el.textContent = text
  el.className = style
  return el
}

async function api(path, method = 'GET') {
  const response = await fetch('/api/' + path, {method})
  const data = await response.json()
  if (!response.ok) throw Error(typeof data.detail === 'string' ? data.detail : '请检查筛选条件')
  return data
}

function stamp(date) {
  return new Date(date + 'Z').toLocaleString('zh-CN', {hour12:false})
}

function meta(item) {
  const line = node('div', item.source + ' · ' + stamp(item.published), 'meta')
  line.append(node('b', '重要度 ' + item.score + '/5'))
  return line
}

function tags(item) {
  const line = node('div', '', 'tags')
  line.append(node('span', item.sentiment, item.sentiment))
  return line
}

function showStory(item, featured) {
  const link = node('a', '阅读原文 ↗')
  link.href = item.link
  link.target = '_blank'
  link.rel = 'noopener noreferrer'
  detail.replaceChildren(meta(item), node('h2', item.title), tags(item),
                         node('p', item.summary || '此来源未提供摘要'), link)
  detail.scrollTop = 0
  if (item.id === featured.id) {
    detail.prepend(node('div', '最重要消息', 'priority'))
  } else {
    const back = node('button', '返回最重要消息', 'priority')
    back.onclick = () => showStory(featured, featured)
    detail.prepend(back)
  }
  for (const row of document.querySelectorAll('.row')) {
    row.classList.toggle('active', row.dataset.id === item.id)
  }
  showPrices(item)
}

function currentMode() {
  if (location.hash.startsWith('#events')) return 'events'
  return location.hash === '#following' ? 'following' : 'news'
}

const storageKey = 'jingcai.following.v1'
function readFollowing() {
  try {
    const saved = JSON.parse(localStorage.getItem(storageKey))
    if (Array.isArray(saved)) return saved.filter(item =>
      item && ['asset', 'asset_group', 'category', 'event'].includes(item.kind) &&
      typeof item.value === 'string' && typeof item.label === 'string')
  } catch {
    // Storage may be disabled in private browsing.
  }
  return []
}

let watched = readFollowing()

function saveFollowing(items) {
  watched = items
  try {
    localStorage.setItem(storageKey, JSON.stringify(items))
  } catch {
    $('#storage-warning').hidden = false
  }
}

function syncStars() {
  for (const button of document.querySelectorAll('.star')) {
    const {label} = button.dataset
    const active = watched.some(button.matchesFollow)
    button.textContent = active ? '★' : '☆'
    button.title = (active ? '取消关注' : '关注') + label
    button.setAttribute('aria-label', button.title)
    button.setAttribute('aria-pressed', String(active))
  }
}

function star(kind, value, label, anchors = [value]) {
  const button = node('button', '', 'star')
  button.dataset.label = label
  button.matchesFollow = item => item.kind === kind && anchors.includes(item.value)
  button.onclick = () => {
    const rest = watched.filter(item => !button.matchesFollow(item))
    if (rest.length === watched.length) rest.push({kind, value, label})
    saveFollowing(rest)
    syncStars()
    if (mode === 'following') {
      page = 1
      load()
    }
  }
  return button
}

function renderWatchlist() {
  const panel = $('#watchlist')
  panel.hidden = mode !== 'following'
  panel.replaceChildren()
  if (panel.hidden) return
  for (const item of watched) {
    const chip = node('div', '', 'chip')
    if (item.kind === 'event') {
      const link = node('a', item.label)
      link.href = '#events/' + item.value + '?from=following'
      chip.append(link)
    } else {
      chip.append(node('span', item.label))
    }
    chip.append(star(item.kind, item.value, item.label))
    panel.append(chip)
  }
  syncStars()
}

window.addEventListener('storage', event => {
  if (event.key && event.key !== storageKey) return
  watched = readFollowing()
  syncStars()
  if (mode === 'following') {
    page = 1
    load()
  }
})

async function followedNews(download = false) {
  const selections = {}
  for (const {kind, value} of watched) {
    if (!selections[kind]) selections[kind] = []
    selections[kind].push(value)
  }
  const query = new URLSearchParams(params)
  query.set('page', page)
  query.set('download', download)
  const response = await fetch('/api/following?' + query, {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(selections)
  })
  if (!response.ok) throw Error('关注资讯读取失败，请检查筛选条件后重试')
  return download ? response.blob() : response.json()
}

$('#export-following').onclick = async () => {
  try {
    const link = node('a', '')
    link.href = URL.createObjectURL(await followedNews(true))
    link.download = '鲸财资讯-我关注的.csv'
    link.click()
    setTimeout(() => URL.revokeObjectURL(link.href), 30000)
  } catch (error) {
    $('#status').textContent = error.message
  }
}

async function load() {
  renderWatchlist()
  $('#following').classList.toggle('active', mode === 'following')
  const request = ++currentRequest
  const list = $('#list')
  $('#export').href = '/api/export?' + params
  $('#export').hidden = mode === 'following'
  $('#export-following').hidden = mode !== 'following'
  $('#export-following').disabled = !watched.length
  $('#feed').classList.toggle('active', mode === 'news')
  $('#events').classList.toggle('active', mode === 'events')
  const timeline = location.hash.match(/^#events\/([a-f0-9]{64})(?:[?]from=following)?$/)
  document.body.classList.toggle('timeline', !!timeline)
  document.body.classList.toggle('event-list', mode === 'events' && !timeline)
  if (timeline) {
    await showTimeline(timeline[1])
    return
  }
  detail.replaceChildren()
  list.replaceChildren(node('div', '正在读取…', 'empty'))
  $('footer').hidden = true
  if (mode === 'following' && !watched.length) {
    list.replaceChildren(node('div', '点击品种、分类或事件旁的空心星号，关注后在这里查看最新资讯。', 'empty'))
    return
  }
  try {
    const data = mode === 'following' ? await followedNews() : await api(mode + '?' + params + '&page=' + page)
    if (request !== currentRequest) return
    if (data.resolved) {
      const updated = new Map()
      for (const item of watched) {
        const value = item.kind === 'event' ? data.resolved[item.value] || item.value : item.value
        updated.set(item.kind + ':' + value, {...item, value})
      }
      const items = [...updated.values()]
      if (JSON.stringify(items) !== JSON.stringify(watched)) {
        saveFollowing(items)
        renderWatchlist()
      }
    }
    list.replaceChildren()
    for (const item of data.items) {
      const row = node('button', '', 'row')
      row.dataset.id = item.id
      if (mode === 'events') {
        row.append(node('div', stamp(item.start) + ' — ' + stamp(item.end), 'meta'),
                   node('strong', item.name + '　·　' + item.count + ' 条'),
                   node('div', item.title),
                   node('div', '最高重要度 ' + item.score + '/5', 'meta'))
      } else {
        row.append(meta(item), node('strong', item.title), tags(item))
      }
      row.onclick = event => {
        $('.row.active')?.classList.remove('active')
        row.classList.add('active')
        if (mode === 'events') {
          location.hash = 'events/' + item.id
          return
        } else {
          showStory(item, data.featured)
        }
        if (event.isTrusted && innerWidth <= 800) detail.scrollIntoView()
      }
      if (mode === 'events') {
        const wrapper = node('div', '', 'event-row')
        wrapper.append(row, star('event', item.id, item.name + ' · ' + stamp(item.start), item.anchors))
        list.append(wrapper)
      } else {
        list.append(row)
      }
    }
    if (mode === 'events') syncStars()
    if (data.featured) showStory(data.featured, data.featured)
    if (!data.items.length) list.append(node('div', '暂无匹配消息', 'empty'))
    $('footer').hidden = false
    $('#page').textContent = '第 ' + page + ' 页'
    $('#prev').disabled = page === 1
    $('#next').disabled = !data.more
  } catch (error) {
    if (request === currentRequest) list.replaceChildren(node('div', error.message, 'empty'))
  }
}

function search() {
  for (let [name, value] of new FormData(form)) {
    if (value && ['start','end'].includes(name)) {
      const date = new Date(value + 'T00:00:00')
      if (name === 'end') date.setDate(date.getDate()+1)
      value = date.toISOString()
    }
    if (value) params.set(name, value)
    else params.delete(name)
  }
  page = 1
  load()
}

function sidebar(id, key, groups, initialGroup) {
  const root = $(id)
  const choice = $('#' + key + '-choice')
  root.replaceChildren()
  choice.textContent = '全部'

  function option(label, value, parent = '') {
    const button = node('button', label, 'option')
    const selected = !value && !parent
    button.setAttribute('aria-pressed', String(selected))
    button.onclick = () => {
      root.querySelector('.option[aria-pressed="true"]').setAttribute('aria-pressed', 'false')
      button.setAttribute('aria-pressed', 'true')
      params.delete(key)
      if (key === 'asset') params.delete('asset_group')
      if (value) params.set(key, value)
      else if (parent) params.set('asset_group', parent)
      choice.textContent = parent && value && value !== parent ? parent + ' / ' + label : parent || label
      if (innerWidth <= 800) root.closest('details').open = false
      search()
    }
    if (!value && !parent) return button
    const wrapper = node('div', '', 'watch-option')
    const name = parent && value && value !== parent ? parent + ' / ' + label : parent || label
    wrapper.append(button, star(value ? key : 'asset_group', value || parent, name))
    return wrapper
  }

  root.append(option('全部', ''))
  for (const [parent, children] of Object.entries(groups)) {
    if (!Object.keys(children).length) {
      root.append(option(parent, parent))
      continue
    }
    const branch = node('details', '', 'branch')
    branch.name = key + '-branch'
    branch.open = parent === initialGroup
    const leaves = node('div', '', 'leaves')
    leaves.append(option('全部' + parent, key === 'category' ? parent : '', parent))
    for (const [label, value] of Object.entries(children)) {
      leaves.append(option(label, value, parent))
    }
    branch.append(node('summary', parent), leaves)
    root.append(branch)
  }
}

if (innerWidth <= 800) {
  for (const panel of document.querySelectorAll('aside > details')) panel.open = false
}

async function poll() {
  try {
    const s = await api('status')
    if (statusKey === null) {
      sidebar('#assets', 'asset', s.asset_menu, '金属')
      sidebar('#categories', 'category', s.category_menu, '股市')
      syncStars()
    }
    $('#refresh').disabled = s.busy
    const last = s.last ? '上次抓取 ' + stamp(s.last) + '　新增 ' + s.added + ' 条' : '等待首次抓取'
    $('#status').textContent = s.error || (s.busy ? '正在抓取…' : last +
      (s.failed.length ? '　抓取失败：' + s.failed.join('、') : ''))
    const key = JSON.stringify([s.last,s.error,s.busy])
    if (key !== statusKey && (!s.busy || statusKey === null)) load()
    statusKey = key
  } catch {
    $('#status').textContent = '服务连接失败，正在重试'
    statusKey = statusKey === null ? null : ''
  }
}
form.onsubmit = event => { event.preventDefault(); search() }
form.onreset = () => {
  params = new URLSearchParams()
  statusKey = null
  page = 1
  poll()
}
$('#refresh').onclick = async () => {
  await api('refresh','POST')
  poll()
}
$('#prev').onclick = () => { page--; load(); scrollTo(0,0) }
$('#next').onclick = () => { page++; load(); scrollTo(0,0) }
$('#following').onclick = () => { location.hash = 'following' }
$('#feed').onclick = () => { location.hash = 'news' }
$('#events').onclick = () => { location.hash = 'events' }
window.onhashchange = () => {
  const next = currentMode()
  if (next !== mode) page = 1
  mode = next
  scrollTo(0,0)
  load()
}
poll()
setInterval(poll, 3000)

async function showPrices(item) {
  if (!item.assets.length) return
  const box = node('div', '', 'quotes')
  detail.append(box)
  try {
    const values = await api('news/' + item.id + '/prices')
    box.append(node('h3', '行情快照'))
    if (!values.length) box.append(node('div', '暂无关联价格', 'meta'))
    for (const value of values) {
      const line = node('div', value.label, 'meta')
      line.append(node('b', Number(value.price).toLocaleString('zh-CN', {maximumFractionDigits: 4})))
      box.append(line, node('small', stamp(value.captured)))
    }
  } catch {
    box.textContent = '行情读取失败'
  }
}

async function showTimeline(id) {
  const panel = node('div', '正在读取时间线…')
  const fromWatchlist = location.hash.endsWith('?from=following')
  const back = node('a', fromWatchlist ? '← 返回我关注的' : '← 返回事件列表')
  back.href = fromWatchlist ? '#following' : '#events'
  detail.replaceChildren(back, panel)
  detail.scrollTop = 0
  try {
    const data = await api('events/' + id)
    const download = node('a', '导出本事件 CSV')
    download.href = '/api/export?event=' + id
    const heading = node('h2', data.name)
    heading.append(star('event', data.id, data.name + ' · ' + stamp(data.items[0].published), data.anchors))
    panel.replaceChildren(heading, download)
    syncStars()
    if (data.label) drawChart(panel, data)
    panel.append(node('h3', '事件时间线 · ' + data.items.length + ' 条'))
    for (const item of data.items) {
      const entry = node('div', '', 'entry')
      const link = node('a', item.title + ' ↗')
      link.href = item.link
      link.target = '_blank'
      link.rel = 'noopener noreferrer'
      entry.append(meta(item), link, tags(item), node('p', item.summary))
      panel.append(entry)
    }
  } catch (error) {
    panel.textContent = error.message
  }
}

function drawChart(panel, data) {
  panel.append(node('h3', data.label + ' · 采集价格'))
  if (!data.prices.length) {
    panel.append(node('div', '该时段暂无行情快照', 'meta'))
    return
  }
  const points = data.prices.map(p => [Date.parse(p.captured + 'Z'), Number(p.price)])
  const messages = data.items.map(item => Date.parse(item.published + 'Z'))
  const first = Math.min(messages[0], points[0][0])
  const last = Math.max(messages.at(-1), points.at(-1)[0])
  const low = points.reduce((a,p) => Math.min(a,p[1]), Infinity)
  const high = points.reduce((a,p) => Math.max(a,p[1]), -Infinity)
  const x = t => 12 + 476 * (t - first) / (last - first || 1)
  const y = p => high === low ? 88 : 154 - 132 * (p - low) / (high - low)
  const canvas = node('canvas', '')
  canvas.width = 1000
  canvas.height = 360
  const ctx = canvas.getContext('2d')
  ctx.scale(2,2)
  ctx.fillStyle = '#f5f9fc'
  ctx.fillRect(0,0,500,180)
  ctx.fillStyle = '#e4aa52'
  for (const t of messages) ctx.fillRect(x(t), 8, 1.5, 164)
  ctx.strokeStyle = ctx.fillStyle = '#007969'
  ctx.lineWidth = 3
  ctx.beginPath()
  for (const [time, value] of points) ctx.lineTo(x(time), y(value))
  ctx.stroke()
  for (const [time, value] of points) {
    ctx.beginPath()
    ctx.arc(x(time), y(value), 4, 0, Math.PI*2)
    ctx.fill()
  }
  const report = node('div', '', 'meta')
  function display(point) {
    report.textContent = new Date(point[0]).toLocaleString('zh-CN') + '　' + point[1]
  }
  display(points.at(-1))
  canvas.onpointermove = event => {
    const pos = event.offsetX / canvas.clientWidth * 500
    display(points.reduce((a,b) => Math.abs(x(a[0])-pos) < Math.abs(x(b[0])-pos) ? a : b))
  }
  panel.append(node('div', '价格范围 ' + low + ' – ' + high + '　橙线为消息发布时间', 'meta'),
               canvas, node('small', new Date(first).toLocaleString('zh-CN') + ' — ' +
               new Date(last).toLocaleString('zh-CN')), report)
}
