const $ = selector => document.querySelector(selector)
const form = $('form')
const detail = $('#detail')
let page = 1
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
  for (const label of new Set([...item.assets, ...item.tags])) line.append(node('span', label))
  return line
}

function showStory(item) {
  const link = node('a', '阅读原文 ↗')
  link.href = item.link
  link.target = '_blank'
  link.rel = 'noopener noreferrer'
  detail.replaceChildren(meta(item), node('h2', item.title), tags(item),
                         node('p', item.summary || '此来源未提供摘要'), link)
  showPrices(item)
}

async function load() {
  const request = ++currentRequest
  const list = $('#list')
  detail.replaceChildren()
  list.replaceChildren(node('div', '正在读取…', 'empty'))
  $('footer').hidden = true
  try {
    const data = await api('news?' + params + '&page=' + page)
    if (request !== currentRequest) return
    list.replaceChildren()
    for (const item of data.items) {
      const row = node('button', '', 'row')
      row.append(meta(item), node('strong', item.title), tags(item))
      row.onclick = event => {
        $('.row.active')?.classList.remove('active')
        row.classList.add('active')
        showStory(item)
        if (event.isTrusted && innerWidth <= 800) detail.scrollIntoView()
      }
      list.append(row)
    }
    if (data.items.length) list.firstChild.click()
    else list.append(node('div', '暂无匹配消息', 'empty'))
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

function sidebar(id, key, labels) {
  const group = $(id)
  group.replaceChildren()
  for (const label of ['', ...labels]) {
    const btn = node('button', label || '全部', label ? '' : 'active')
    btn.onclick = () => {
      group.querySelector('.active').classList.remove('active')
      btn.classList.add('active')
      params.set(key, label)
      search()
    }
    group.append(btn)
  }
}

async function poll() {
  try {
    const s = await api('status')
    if (statusKey === null) {
      sidebar('#assets','asset',s.assets)
      sidebar('#categories','category',s.categories)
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
    statusKey = ''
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
$('#feed').onclick = search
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
