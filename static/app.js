const $ = selector => document.querySelector(selector)
const form = $('form')
const detail = $('#detail')
const notificationCenter = $('#notification-center')
let page = 1
let menus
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

async function api(path, method = 'GET', body) {
  const options = {method}
  if (body) {
    options.headers = {'Content-Type': 'application/json'}
    options.body = JSON.stringify(body)
  }
  const response = await fetch('/api/' + path, options)
  if (response.status === 401) location.reload()
  const data = await response.json()
  if (!response.ok) throw Error(typeof data.detail === 'string' ? data.detail : '请检查筛选条件')
  return data
}

function stamp(date) {
  return new Date(date + 'Z').toLocaleString('zh-CN', {hour12:false})
}

function meta(item) {
  const line = node('div', item.source + ' · ' + stamp(item.published), 'meta')
  line.append(node('b', '重要度 ' + item.score + '/5'), viewedBadge(item.id))
  return line
}

function tags(item) {
  const line = node('div', '', 'tags')
  line.append(node('span', item.sentiment, item.sentiment))
  return line
}

function originalLink(item, label) {
  const link = node('a', label + ' ↗')
  link.href = item.link
  link.target = '_blank'
  link.rel = 'noopener noreferrer'
  link.addEventListener('click', () => markViewed(item.id))
  link.addEventListener('auxclick', event => {
    if (event.button === 1) markViewed(item.id)
  })
  return link
}

function showStory(item, featured) {
  detail.replaceChildren(meta(item), node('h2', item.title), tags(item),
                         node('p', item.summary || '此来源未提供摘要'), originalLink(item, '阅读原文'))
  detail.scrollTop = 0
  if (!featured) {
    const back = node('a', '← 返回资讯列表', 'story-back')
    back.href = '#news'
    detail.prepend(back)
  } else if (item.id === featured.id) {
    detail.prepend(node('div', '最重要消息', 'priority'))
  } else {
    const back = node('button', '返回最重要消息', 'priority')
    back.onclick = () => {
      markViewed(featured.id)
      showStory(featured, featured)
    }
    detail.prepend(back)
  }
  for (const row of document.querySelectorAll('.row')) {
    row.classList.toggle('active', row.dataset.id === item.id)
  }
  showPrices(item)
}

function currentMode() {
  if (location.hash === '#subscriptions' && menus?.is_admin) return 'subscriptions'
  if (location.hash.startsWith('#events')) return 'events'
  return location.hash === '#following' ? 'following' : 'news'
}

let storageKey = 'jingcai.following.v1'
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

let watched = []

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
  renderSidebar()
  for (const item of watched) {
    if (item.kind !== 'event') continue
    const chip = node('div', '', 'chip')
    const link = node('a', item.label)
    link.href = '#events/' + item.value + '?from=following'
    chip.append(link)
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
  const story = location.hash.match(/^#news\/([a-f0-9]{64})$/)
  document.body.classList.toggle('timeline', !!timeline)
  document.body.classList.toggle('story-view', !!story)
  document.body.classList.toggle('event-list', mode === 'events' && !timeline)
  const managing = mode === 'subscriptions'
  $('#subscriptions').classList.toggle('active', managing)
  document.body.classList.toggle('managing', managing)
  $('#subscriptions-panel').hidden = !managing
  if (managing) {
    await showSubscriptions(request)
    return
  }
  if (timeline) {
    await showTimeline(timeline[1])
    return
  }
  if (story) {
    detail.replaceChildren(node('p', '正在读取资讯…'))
    try {
      const item = await api('news/' + story[1])
      if (request !== currentRequest) return
      markViewed(item.id)
      showStory(item)
    } catch (error) {
      if (request === currentRequest) detail.replaceChildren(node('p', error.message))
    }
    return
  }
  detail.replaceChildren()
  list.replaceChildren(node('div', '正在读取…', 'empty'))
  $('footer').hidden = true
  if (mode === 'following' && !watched.length) {
    list.replaceChildren(node('div', '请到“资讯列表”关注品种或分类，或到“事件追溯”关注事件。', 'empty'))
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
          markViewed(item.id)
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

function renderSidebar() {
  if (!menus) return
  sidebar('#assets', 'asset', menus.asset_menu, '金属')
  sidebar('#categories', 'category', menus.category_menu, '股市')
  syncStars()
}

function sidebar(id, key, groups, initialGroup) {
  const root = $(id)
  const choice = $('#' + key + '-choice')
  root.replaceChildren()
  choice.textContent = '全部'

  const keys = key === 'asset' ? ['asset', 'asset_group'] : ['category']
  const follows = watched.filter(item => keys.includes(item.kind))
  if (mode === 'following') {
    for (const kind of keys) {
      if (!follows.some(item => item.kind === kind && item.value === params.get(kind))) {
        params.delete(kind)
      }
    }
    if (!follows.length) {
      choice.textContent = '暂无关注'
      return
    }
  }

  function option(label, value, parent = '', kind = value ? key : 'asset_group') {
    const button = node('button', label, 'option')
    const name = parent && value && value !== parent ? parent + ' / ' + label : parent || label
    const target = value || parent
    const selected = target ? params.get(kind) === target : keys.every(k => !params.has(k))
    if (selected) choice.textContent = name
    button.setAttribute('aria-pressed', String(selected))
    button.onclick = () => {
      root.querySelector('.option[aria-pressed="true"]').setAttribute('aria-pressed', 'false')
      button.setAttribute('aria-pressed', 'true')
      for (const k of keys) params.delete(k)
      if (target) params.set(kind, target)
      choice.textContent = name
      if (innerWidth <= 800) root.closest('details').open = false
      search()
    }
    if (!value && !parent) return button
    const wrapper = node('div', '', 'watch-option')
    wrapper.append(button, star(kind, target, name))
    return wrapper
  }

  root.append(option('全部', ''))
  if (mode === 'following') {
    for (const item of follows) root.append(option(item.label, item.value, '', item.kind))
    return
  }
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

let collecting = false
let activeSource = null

function updateControls(busy, source) {
  collecting = busy
  activeSource = source
  $('#refresh').disabled = busy
  $('#collect-all').disabled = busy
  $('#collect-all').textContent = busy && source === null ? '正在抓取全部…' : '一键抓取全部'
  for (const button of document.querySelectorAll('#feed-rows .collect-source')) {
    button.disabled = busy
    button.textContent = busy && source === button.dataset.source ? '抓取中…' : '抓取'
  }
}

async function showSubscriptions(request) {
  const rows = $('#feed-rows')
  try {
    const data = await api('subscriptions')
    if (request !== currentRequest) return
    $('#feed-count').textContent = data.items.length + ' 个来源'
    rows.replaceChildren()
    for (const item of data.items) {
      const row = node('tr', '')
      const state = node('td', '尚未抓取')
      if (item.success !== null) {
        state.replaceChildren(node('span', item.success ? '成功' : '失败', item.success ? 'ok' : 'failed'))
      }
      const action = node('td', '')
      const button = node('button', '抓取', 'collect-source')
      button.dataset.source = item.source
      button.setAttribute('aria-label', '抓取 ' + item.source)
      button.onclick = () => startCollection(item.source)
      const remove = node('button', '移除', 'remove-source')
      remove.setAttribute('aria-label', '移除 ' + item.source)
      remove.onclick = () => removeSubscription(item.source, remove)
      action.append(button, remove)
      row.append(node('th', item.source), node('td', item.count.toLocaleString('zh-CN')),
                 state, node('td', item.last ? stamp(item.last) : '—'), action)
      rows.append(row)
    }
    if (!data.items.length) {
      const row = node('tr', '')
      const message = node('td', '暂无订阅，请添加 RSS 或 Atom 地址。', 'empty')
      message.colSpan = 5
      row.append(message)
      rows.append(row)
    }
    updateControls(collecting, activeSource)
  } catch (error) {
    if (request !== currentRequest) return
    const row = node('tr', '')
    const message = node('td', error.message, 'empty')
    message.colSpan = 5
    row.append(message)
    rows.replaceChildren(row)
    statusKey = ''
  }
}

const subscriptionForm = $('#subscription-form')
const subscriptionMessage = $('#subscription-message')

function showSubscriptionMessage(text, error = false) {
  subscriptionMessage.textContent = text
  subscriptionMessage.hidden = !text
  subscriptionMessage.classList.toggle('failed', error)
}

function toggleSubscriptionForm(open) {
  subscriptionForm.hidden = !open
  $('#add-subscription').setAttribute('aria-expanded', String(open))
  if (open) subscriptionForm.elements.source.focus()
}

$('#add-subscription').onclick = () => toggleSubscriptionForm(subscriptionForm.hidden)
subscriptionForm.onreset = () => toggleSubscriptionForm(false)
subscriptionForm.onsubmit = async event => {
  event.preventDefault()
  const submit = subscriptionForm.querySelector('[type="submit"]')
  submit.disabled = true
  showSubscriptionMessage('')
  try {
    const item = await api('subscriptions', 'POST', Object.fromEntries(new FormData(subscriptionForm)))
    subscriptionForm.reset()
    showSubscriptionMessage('已添加“' + item.source + '”')
    if (mode === 'subscriptions') load()
  } catch (error) {
    showSubscriptionMessage(error.message, true)
  } finally {
    submit.disabled = false
  }
}

async function removeSubscription(source, button) {
  if (!confirm('移除“' + source + '”？已抓取的资讯会保留。')) return
  button.disabled = true
  showSubscriptionMessage('')
  try {
    await api('subscriptions?' + new URLSearchParams({source}), 'DELETE')
    showSubscriptionMessage('已移除“' + source + '”')
    if (mode === 'subscriptions') load()
  } catch (error) {
    showSubscriptionMessage(error.message, true)
  } finally {
    button.disabled = false
  }
}

async function startCollection(source = null) {
  updateControls(true, source)
  try {
    const query = source === null ? '' : '?' + new URLSearchParams({source})
    await api('refresh' + query, 'POST')
    await poll()
  } catch (error) {
    $('#status').textContent = error.message
    updateControls(false, null)
  }
}

let lastAlert = null
let notificationKey
let checkingNotifications = false
let viewedKey
let viewed = new Set()

function storedViews() {
  try {
    const saved = JSON.parse(localStorage.getItem(viewedKey))
    return Array.isArray(saved) ? saved : []
  } catch {
    return []
  }
}

function viewedBadge(id) {
  const badge = node('span', '已查看', 'viewed')
  badge.dataset.story = id
  badge.hidden = !viewed.has(id)
  return badge
}

function markViewed(id) {
  if (viewed.has(id)) return
  viewed.add(id)
  try {
    localStorage.setItem(viewedKey, JSON.stringify([...new Set([...storedViews(), ...viewed])]))
  } catch {
    // Keep the mark in this tab when browser storage is unavailable.
  }
  syncViews()
}

function syncViews() {
  for (const badge of document.querySelectorAll('.viewed')) {
    badge.hidden = !viewed.has(badge.dataset.story)
  }
}

window.addEventListener('storage', event => {
  if (event.key !== viewedKey) return
  viewed = new Set([...viewed, ...storedViews()])
  syncViews()
})

function openStory(id) {
  if (notificationCenter.open) notificationCenter.close()
  const hash = '#news/' + id
  if (location.hash === hash) load()
  else location.hash = hash
}

function setupAccount(username) {
  const preferenceId = menus.account_id === 'legacy' ? username : ':' + menus.account_id
  if (!menus.is_admin) storageKey += '.' + preferenceId
  watched = readFollowing()
  $('#username').textContent = username
  $('#account').hidden = false
  for (const selector of ['#subscriptions', '#refresh', '#manage-users']) {
    $(selector).hidden = !menus.is_admin
  }
  notificationKey = 'jingcai.notify.' + preferenceId
  viewedKey = 'jingcai.viewed.' + preferenceId
  viewed = new Set(storedViews())
  $('#notify').onclick = async () => {
    try {
      if (localStorage.getItem(notificationKey)) {
        localStorage.removeItem(notificationKey)
      } else if (await Notification.requestPermission() === 'granted') {
        localStorage.setItem(notificationKey, 'on')
      }
      checkNotifications()
    } catch {
      $('#notify').textContent = '通知不可用'
    }
  }
}

async function checkNotifications() {
  const button = $('#notify')
  try {
    if (!window.isSecureContext || !window.Notification) {
      button.disabled = true
      button.textContent = '当前环境不支持通知'
      return
    }
    const enabled = Notification.permission === 'granted' && !!localStorage.getItem(notificationKey)
    button.disabled = Notification.permission === 'denied'
    button.textContent = button.disabled ? '请在浏览器中允许通知' :
      enabled ? '关闭重要资讯通知' : '开启重要资讯通知'
    if (!enabled) lastAlert = null
    if (!enabled || checkingNotifications) return
  } catch {
    button.textContent = '通知不可用'
    return
  }
  checkingNotifications = true
  try {
    const previous = lastAlert
    const {items} = await api('notifications?after=' + (previous ?? 0))
    if (Notification.permission !== 'granted' || !localStorage.getItem(notificationKey)) return
    lastAlert = items.at(-1)?.id ?? previous ?? 0
    if (previous === null) return
    for (const {id, story, count} of items) {
      const notification = new Notification('鲸财资讯 · ' + count + ' 条重要资讯', {
        body: story.source + ' · ' + story.title, tag: 'jingcai-' + id
      })
      notification.onclick = () => {
        window.focus()
        openStory(story.id)
        notification.close()
      }
    }
  } catch {
    // The next poll retries if the server could not be reached.
  } finally {
    checkingNotifications = false
  }
}

const notificationItems = $('#notification-items')
const notificationMessage = $('#notification-message')
const moreNotifications = $('#more-notifications')
let notificationCursor
let notificationRequest = 0

async function loadNotifications(before) {
  const request = ++notificationRequest
  moreNotifications.hidden = true
  notificationMessage.textContent = '正在读取…'
  try {
    const {items, more} = await api('notifications' + (before ? '?before=' + before : ''))
    if (request !== notificationRequest) return
    notificationMessage.textContent = items.length || before ? '' : '暂无最新通知'
    for (const batch of items) {
      const group = node('div', '')
      group.append(node('h3', stamp(batch.created) + ' · ' + batch.stories.length + ' 条重要资讯'))
      for (const item of batch.stories) {
        const link = node('a', '')
        link.href = '#news/' + item.id
        const info = node('div', item.source, 'meta')
        info.append(node('b', '重要度 ' + item.score + '/5'), viewedBadge(item.id))
        link.append(node('strong', item.title), info)
        link.onclick = event => {
          if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
          event.preventDefault()
          openStory(item.id)
        }
        group.append(link)
      }
      notificationItems.append(group)
    }
    notificationCursor = items.at(-1)?.id
    moreNotifications.textContent = '加载更多'
    moreNotifications.hidden = !more
  } catch (error) {
    if (request !== notificationRequest) return
    notificationMessage.textContent = error.message
    moreNotifications.textContent = '重试'
    moreNotifications.hidden = false
  }
}

$('#notifications').onclick = () => {
  notificationItems.replaceChildren()
  notificationCursor = undefined
  notificationCenter.showModal()
  loadNotifications()
}
$('#close-notifications').onclick = () => notificationCenter.close()
moreNotifications.onclick = () => loadNotifications(notificationCursor)

$('#logout').onclick = async () => {
  try {
    await api('logout', 'POST')
    location.replace('/')
  } catch (error) {
    $('#status').textContent = error.message
  }
}
const userDialog = $('#user-management')
const userForm = $('#create-user')
const userMessage = $('#user-message')
let userRequest = 0

async function refreshUsers() {
  const request = ++userRequest
  const list = $('#user-list')
  list.textContent = '正在读取用户…'
  try {
    const {items} = await api('users')
    if (request !== userRequest) return
    list.replaceChildren()
    for (const user of items) {
      const row = node('li', '')
      row.append(node('strong', user.username), node('span', user.is_admin ? '管理员' : '普通用户'))
      if (!user.is_admin) {
        const remove = node('button', '删除', 'delete-user')
        remove.setAttribute('aria-label', '删除用户 ' + user.username)
        remove.onclick = async () => {
          if (!confirm('确认删除用户“' + user.username + '”？该用户所有设备将退出登录。')) return
          remove.disabled = true
          try {
            const query = new URLSearchParams({username:user.username, account_id:user.account_id})
            await api('users?' + query, 'DELETE')
            userMessage.textContent = '已删除用户 ' + user.username
            await refreshUsers()
          } catch (error) {
            remove.disabled = false
            userMessage.textContent = error.message
          }
        }
        row.append(remove)
      }
      list.append(row)
    }
  } catch (error) {
    if (request === userRequest) list.textContent = error.message
  }
}

$('#manage-users').onclick = () => {
  $('#account').open = false
  userForm.reset()
  userMessage.textContent = ''
  userDialog.showModal()
  refreshUsers()
}
$('#close-users').onclick = () => userDialog.close()
userDialog.onclose = () => userForm.reset()
userForm.onsubmit = async event => {
  event.preventDefault()
  const submit = userForm.querySelector('button')
  submit.disabled = true
  try {
    const user = await api('users', 'POST', Object.fromEntries(new FormData(userForm)))
    userForm.reset()
    userMessage.textContent = '已创建用户 ' + user.username
    await refreshUsers()
  } catch (error) {
    userMessage.textContent = error.message
  } finally {
    submit.disabled = false
  }
}

async function poll() {
  try {
    const s = await api('status')
    if (menus && (menus.username !== s.username || menus.account_id !== s.account_id)) return location.reload()
    if (!menus) {
      menus = s
      mode = currentMode()
      setupAccount(s.username)
    }
    checkNotifications()
    if (statusKey === null) {
      renderSidebar()
    }
    updateControls(s.busy, s.source)
    const last = s.last ? '上次抓取 ' + stamp(s.last) + '　新增 ' + s.added + ' 条' : '等待首次抓取'
    $('#status').textContent = s.error || (s.busy ? '正在抓取 ' + (s.source || '全部订阅') + '…' : last +
      (s.failed.length ? '　抓取失败：' + s.failed.join('、') : ''))
    const key = JSON.stringify([s.last,s.error,s.busy,s.source])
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
$('#refresh').onclick = () => startCollection()
$('#collect-all').onclick = () => startCollection()
$('#subscriptions').onclick = () => { location.hash = 'subscriptions' }
$('#prev').onclick = () => { page--; load(); scrollTo(0,0) }
$('#next').onclick = () => { page++; load(); scrollTo(0,0) }
$('#following').onclick = () => { location.hash = 'following' }
$('#feed').onclick = () => { location.hash = 'news' }
$('#events').onclick = () => { location.hash = 'events' }
window.onhashchange = () => {
  const next = currentMode()
  if (next !== mode) page = 1
  const switchSidebar = (mode === 'following') !== (next === 'following')
  mode = next
  if (switchSidebar) {
    for (const key of ['asset', 'asset_group', 'category']) params.delete(key)
    renderSidebar()
  }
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
    for (const item of [...data.items].reverse()) {
      const entry = node('div', '', 'entry')
      entry.append(meta(item), originalLink(item, item.title), tags(item), node('p', item.summary))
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
