const { createApp } = Vue;

const orderLabels = {
  pending: '待配送', picked: '已取餐', handover: '已交接', in_campus: '校内运输中',
  arrived_site: '已达楼下站点', dorm_delivery: '配送中', delivered: '已到寝完成',
  cancelled: '已取消', abnormal: '异常'
};
/* 配送环节选项（与后端 NODE_TYPES 一致，管理员看轨迹后自行选择） */
const nodeOptions = [
  { key: 'pickup', label: '商家取餐' },
  { key: 'external_handover', label: '校外交接' },
  { key: 'internal_transport', label: '校内运输' },
  { key: 'site_arrival', label: '到达楼下站点' },
  { key: 'dorm_delivery', label: '到寝交付' },
  { key: 'completed', label: '配送完成' },
];

const statusFlow = ['pending', 'picked', 'handover', 'in_campus', 'arrived_site', 'dorm_delivery', 'delivered'];

createApp({
  data() {
    return {
      current: 'dashboard',
      tabs: [
        { id: 'dashboard', name: '概览', icon: '📊' },
        { id: 'people', name: '人员管理', icon: '👥' },
        { id: 'orders', name: '订单管理', icon: '📦' },
        { id: 'tracking', name: '配送轨迹', icon: '🛤️' },
        { id: 'photos', name: '照片审核', icon: '🖼️' },
        { id: 'anomalies', name: '异常应急', icon: '🚨' },
        { id: 'dispatch', name: '统筹调度', icon: '🚚' },
        { id: 'notifications', name: '通知中心', icon: '🔔' },
        { id: 'assistant', name: 'AI 助手', icon: '🤖' },

        { id: 'profile', name: '个人中心', icon: '👤' },
      ],
      orderLabels,
      meta: {},
      stats: { total: 0, in_transit: 0, delivered: 0, abnormal: 0, statusCounts: [] },
      notifications: [],

      notificationFilter: 'all',
      notifOpen: { anomaly: true, flow: true, risk: true, other: true },

      // 私聊面板 + AI 助手共用一个 chat 对象（曾分两处定义，后者覆盖前者导致
      // chat.threads 变 undefined，chatUnread 里 .reduce 崩溃 → 整页白屏）
      chat: {
        panel: 'notice', threads: [], activeId: null, messages: [], draft: '',
        contacts: [], peer: null,
        pmKeyword: '', pmFilter: 'all',
        input: '', loading: false, autoApprove: false, imageBase64: '', imagePreview: '',
      },
      orders: [],
      orderFilter: { keyword: '', status: '' },
      trackPings: [],
      twinBuilding: '致远居6栋',
      newOrderDir: { buildings: [], people: [] },
      noField: '',
      locHint: '',
      anomalyTab: 'case',
      anomalyCustomType: '',
      caseInputs: {},
      nodeOptions: nodeOptions,
      archiveList: [],
      archiveCategories: [],
      archiveGroup: '',
      archiveKey: '',
      archiveKeyword: '',
      trackSuggestOpen: false,
      traceState: {},   // { [anomalyId]: { open, data } }
      settleModal: { show: false, anomaly: null, orderNo: '', parties: [],
                     targetId: null, penaltyId: null, amount: 5, note: '', submitting: false },
      feedbackList: [],
      feedbackForm: { title: '', description: '', photos: [], photoName: '', photoPreview: '' },
      orderSuggestOpen: false,
      orderSuggestIndex: -1,
      showCreate: false,
      locating: false,
      newOrder: { order_no: '', customer_name: '', dorm_building: '', dorm_room: '', vendor_name: '', food_items: '', source: 'manual', longitude: '', latitude: '' },

      trackOrderNo: '',
      trackLog: {},

      photoView: null,

      photoOrderId: null,
      photoNodeId: null,
      photoNodes: [],
      photoBase64: '',
      photoPreview: '',
      photoResult: null,

      unreadTotal: 0,

      anomalyOrderId: null,
      anomalyType: 'not_delivered',
      anomalyReporter: '',
      anomalies: [],

      contactModal: { show: false, anomaly: null, contacts: null, kind: '', detail: '' },
      // 全局提示 / 确认对话框（替代原生 alert / confirm）
      uiDialog: {
        show: false, type: 'info', title: '', subtitle: '', message: '',
        okText: '知道了', cancelText: '',
        withInput: false, input: '', inputPlaceholder: '',
      },
      _uiResolve: null,

      dispatch: { plan: null, tripOrders: null, selectedTrip: 0 },

      gps: { show: false, order: null, advance: false, longitude: '', latitude: '', photoBase64: '', photoPreview: '', photoName: '', photoExt: 'png', locationSource: 'manual', indoorBuilding: '', indoorFloor: '', indoorRoom: '', spaceBuildings: [], spaceFloors: [], spaceRooms: [] },


      authed: false,
      me: null,
      token: '',
      authMode: 'login',
      authForm: { name: '', phone: '', email: '', password: '', role: 'driver' },

      currentRole: '',
      roles: [
        { id: 'admin', name: '管理员', icon: '🏫', tip: '统筹调度 · 照片审核 · 异常处置', desc: '平台统筹视角：全程监控订单、照片审核、异常处置、车次与人力调度。', tabs: ['dashboard', 'people', 'orders', 'tracking', 'photos', 'anomalies', 'dispatch', 'notifications', 'assistant', 'profile'] },
        { id: 'driver', name: '运输车驾驶员', icon: '🚚', tip: '校门交接 · 车次运输', desc: '运输车驾驶员：在校门接收各楼栋货物并按车次运往楼下站点，上报车辆位置与到站记录。', tabs: ['orders', 'tracking', 'photos', 'anomalies', 'notifications', 'assistant', 'profile'] },
        { id: 'station', name: '楼下站点人员', icon: '🏬', tip: '室内定位 · 楼道交接', desc: '楼下站点人员：在楼下站点接收货物并送到寝室，按楼栋 + 楼层 + 寝室定位，可查看室内平面图。', tabs: ['orders', 'tracking', 'photos', 'anomalies', 'notifications', 'assistant', 'profile'] },
        { id: 'student', name: '学生', icon: '👨‍🎓', tip: '查轨迹 · 上报异常 · 接收反馈', desc: '学生端：查看自己的订单和配送轨迹、上报异常、接收处理反馈。', tabs: ['orders', 'tracking', 'anomalies', 'notifications', 'assistant', 'profile'] },
      ],

      profile: {
        pw: { old: '', new1: '', new2: '' },
        info: { name: '', email: '', password: '', code: '', dorm_building: '', dorm_room: '' },
        switch: { password: '' },
        del: { password: '' },
      },
      forgot: { show: false, email: '', code: '', role: 'student', password: '' },

      people: {
        list: [],
        keyword: '',
        detail: null,
        orders: [],
        resetRole: '',
        resetPwd: '',
        rechargeAmount: '',
        rechargeDesc: '',
      },
      balance: { transactions: [] },

      // （chat 的 AI 助手字段已并入上面的 chat 对象，此处不再重复定义）

      // 每个角色一条独立会话：切换角色时互不干扰
      chats: {
        admin: { thread_id: '', messages: [] },
        driver: { thread_id: '', messages: [] },
        station: { thread_id: '', messages: [] },
        student: { thread_id: '', messages: [] },
      },
    };
  },

  computed: {
    currentChat() {
      return this.chats[this.currentRole] || this.chats.admin;
    },
    visibleTabs() {
      const role = this.roles.find(r => r.id === this.currentRole);
      const tabs = this.tabs.filter(t => (role ? role.tabs : []).includes(t.id));
      if (this.currentRole === 'student') {
        return tabs.map(t => t.id === 'orders' ? { ...t, name: '我的订单' } : t);
      }
      return tabs;
    },
    unreadCount() {
      return this.unreadTotal;
    },
    notifGroups() {
      const defs = [
        { key: 'anomaly', label: '异常处置' },
        { key: 'flow', label: '配送流程' },
        { key: 'risk', label: '风险权重' },
        { key: 'other', label: '其他消息' },
      ];
      const all = this.filteredNotifications();
      return defs
        .map(d => {
          const items = all.filter(n => this.notifCategory(n) === d.key);
          return { ...d, items, unread: items.filter(n => !n.is_read).length };
        })
        .filter(g => g.items.length || g.key !== 'other');
    },

    notifLatest() {
      return this.filteredNotifications().slice(0, 6);
    },

    trackPosLabel() { return this.trackPosLabelText(); },

    /* 用餐人建议：楼栋已填则只列该楼；关键词以开头者优先 */
    noPersonOptions() {
      const kw = (this.newOrder.customer_name || '').trim();
      const b = (this.newOrder.dorm_building || '').trim();
      let list = this.newOrderDir.people || [];
      if (b) list = list.filter(p => p.building && p.building.indexOf(b) >= 0);
      if (kw) list = list.filter(p => p.name && p.name.indexOf(kw) >= 0);
      return list.slice().sort((x, y) => {
        const a = (kw && x.name.startsWith(kw)) ? 0 : 1;
        const c = (kw && y.name.startsWith(kw)) ? 0 : 1;
        return a - c || x.name.localeCompare(y.name, 'zh');
      }).slice(0, 8);
    },

    /* 楼栋建议：已填姓名时把该人所在的楼栋排前面 */
    noBuildingOptions() {
      const kw = (this.newOrder.dorm_building || '').trim();
      const name = (this.newOrder.customer_name || '').trim();
      let list = (this.newOrderDir.buildings || []).slice();
      if (name) {
        const mine = (this.newOrderDir.people || [])
          .filter(p => p.name === name && p.building).map(p => p.building);
        if (mine.length) list = Array.from(new Set([...mine, ...list]));
      }
      if (kw) list = list.filter(b => b.indexOf(kw) >= 0);
      return list.slice(0, 8);
    },

    /* 寝室号建议：按已填楼栋过滤 */
    noRoomOptions() {
      const b = (this.newOrder.dorm_building || '').trim();
      const kw = String(this.newOrder.dorm_room || '').trim();
      let list = (this.newOrderDir.people || []);
      if (b) list = list.filter(p => p.building && p.building.indexOf(b) >= 0);
      let rooms = Array.from(new Set(list.map(p => p.room).filter(Boolean)));
      if (kw) rooms = rooms.filter(r => r.indexOf(kw) >= 0);
      return rooms.slice(0, 10);
    },

    trackPosHint() {
      const o = this.trackLog.order;
      if (!o) return '';
      const afterSite = ['arrived_site', 'dorm_delivery', 'delivered'].indexOf(o.status) !== -1;
      if (afterSite) {
        return '订单已进入楼下站点，位置在此固定（室内不做 GPS 定位）。楼道内请用「室内图」按楼栋 + 楼层 + 寝室号送达，送达后上传照片验收。';
      }
      return '位置由配送侧浏览器自动定位每 5 秒上报（橙线），蓝色虚线为已发生的业务环节。';
    },

    /* 订单搜索建议：本地对已加载列表做匹配，输入片段即可选中 */
    orderSuggestions() {
      const kw = (this.orderFilter.keyword || '').trim().toLowerCase();
      if (!kw) return [];
      return (this.orders || []).filter(o => {
        const hay = [o.order_no, o.customer_name, o.dorm_building, o.dorm_room,
          o.vendor_name, o.customer_phone].filter(Boolean).join(' ').toLowerCase();
        return hay.includes(kw);
      }).slice(0, 8);
    },

    chatUnread() {
      return this.chat.threads.reduce((sum, t) => sum + (t.unread || 0), 0);
    },

    chatActiveThread() {
      return this.chat.threads.find(t => t.id === this.chat.activeId) || null;
    },

    /* 联系人筛选器（含各角色数量） */
    pmFilters() {
      const list = this.chat.contacts || [];
      const cnt = (k) => list.filter(c => c.role_key === k).length;
      return [
        { key: 'all', label: '全部', count: list.length },
        { key: 'admin', label: '管理员', count: cnt('admin') },
        { key: 'delivery', label: '配送', count: cnt('driver') + cnt('station') + cnt('rider') },
        { key: 'student', label: '学生', count: cnt('student') },
      ].filter(f => f.key === 'all' || f.count > 0);
    },

    /* 联系人列表：后端已按「置顶 + 最近订单时间」排好，这里只做搜索与筛选 */
    pmContacts() {
      const kw = (this.chat.pmKeyword || '').trim().toLowerCase();
      const f = this.chat.pmFilter || 'all';
      return (this.chat.contacts || []).filter(c => {
        if (f !== 'all') {
          if (f === 'delivery') {
            if (!['driver', 'station', 'rider'].includes(c.role_key)) return false;
          } else if (c.role_key !== f) {
            return false;
          }
        }
        if (!kw) return true;
        const hay = [c.name, c.phone, c.last_order_no, c.last_message]
          .filter(Boolean).join(' ').toLowerCase();
        return hay.includes(kw);
      });
    },

    currentRoleDesc() {
      const role = this.roles.find(r => r.id === this.currentRole);
      return role ? role.desc : '';
    },
    signupRoles() {
      return this.roles.filter(r => r.id !== 'admin');
    },

  },

  mounted() {
    this.startPingLoop();
    /* 原生 alert 太土：全局替换为美化对话框（非阻塞，调用方语义不受影响） */
    this._origAlert = window.alert;
    window.alert = (msg) => {
      const text = String(msg == null ? '' : msg);
      const type = /成功|已更新|已发送|已完成|已设置/.test(text) ? 'success'
        : /失败|错误|不正确|不可用|无法|异常|已注册|请填写|请输入|请选择|必须/.test(text) ? 'warn'
        : 'info';
      return this.uiAlert(text, { type });
    };
    this._onKeydown = (e) => {
      if (!this.uiDialog.show) return;
      if (e.key === 'Escape') { e.preventDefault(); this.uiDialogClose(false); }
      else if (e.key === 'Enter') { e.preventDefault(); this.uiDialogClose(true); }
    };
    document.addEventListener('keydown', this._onKeydown);

    this.loadAll();
    setInterval(() => this.refreshNotifications(), 5000);
    setInterval(() => { if (this.current === 'dispatch' && this.dispatch.plan) this.refreshRiders(); }, 10000);
    setInterval(() => { if (this.current === 'dispatch') this.refreshDispatchPlan(); }, 12000);
    window.addEventListener('resize', this.resizeCharts);
  },

  methods: {
    roleName(id) {
      const r = this.roles.find(r => r.id === id);
      return r ? r.name : id;
    },

    switchTab(id) {
      this.current = id;
      if (id === 'dashboard') this.$nextTick(() => this.renderOverviewChart());
      if (id === 'orders') this.loadOrders();
      if (id === 'anomalies') this.loadAnomalies();
      if (id === 'notifications') this.refreshNotifications();
      if (id === 'photos') this.loadOrders();
      if (id === 'dispatch') this.drawMapSoon();
      if (id === 'assistant') this.renderAllCharts();
      if (id === 'profile') { this.initProfile(); this.loadTransactions(); }
      if (id === 'people') this.loadPeople();
    },

    ensureThreadId() {
      const c = this.currentChat;
      if (!c.thread_id) {
        const uid = this.me && this.me.id ? this.me.id : 0;
        c.thread_id = `${uid}_${this.currentRole}`;
      }
      return c.thread_id;
    },

    newChat() {
      const c = this.currentChat;
      const uid = this.me && this.me.id ? this.me.id : 0;
      c.thread_id = `${uid}_${this.currentRole}_${Date.now()}`;
      c.messages = [];
      this.chat.input = '';
    },

    async sendChat() {
      const text = this.chat.input.trim();
      if ((!text && !this.chat.imageBase64) || this.chat.loading) return;
      const c = this.currentChat;
      const threadId = this.ensureThreadId();
      const imgData = this.chat.imageBase64;
      const imgPreview = this.chat.imagePreview;
      c.messages.push({ role: 'user', content: text || '（发送了一张图片）', image: imgPreview || null });
      this.chat.input = '';
      this.chat.imageBase64 = '';
      this.chat.imagePreview = '';
      this.chat.loading = true;
      this.scrollChat();
      try {
        const r = await this.api('POST', '/api/assistant/chat', {
          message: text,
          thread_id: threadId,
          image_base64: imgData || null,
          auto_approve: this.chat.autoApprove,
        });
        const reply = r && r.reply ? r.reply : (r && r.detail ? r.detail : '助手暂时无法响应，请稍后再试。');
        if (r && r.thread_id) c.thread_id = r.thread_id;
        const table = r && r.table ? r.table : null;
        if (table && table.chart) {
          table.chart.dom_id = 'chart_' + Date.now() + '_' + Math.random().toString(36).slice(2, 7);
        }
        c.messages.push({ role: 'assistant', content: reply, table });
        if (table && table.chart) this.renderChart(table.chart);
      } catch (e) {
        c.messages.push({ role: 'assistant', content: '网络异常，请稍后再试。' });
      }
      this.chat.loading = false;
      this.scrollChat();
    },

    onChatImagePick(e) {
      const file = e.target.files[0];
      if (!file) return;
      const reader = new FileReader();
      reader.onload = () => {
        this.chat.imageBase64 = reader.result.split(',')[1] || '';
        this.chat.imagePreview = reader.result;
      };
      reader.readAsDataURL(file);
      e.target.value = '';
    },

    clearChatImage() {
      this.chat.imageBase64 = '';
      this.chat.imagePreview = '';
    },

    renderChart(chart) {
      this.$nextTick(() => {
        const el = document.getElementById(chart.dom_id);
        if (!el || typeof echarts === 'undefined') return;
        let instance = echarts.getInstanceByDom(el);
        if (!instance) instance = echarts.init(el);
        let option;
        if (chart.type === 'pie') {
          option = {
            tooltip: { trigger: 'item', formatter: '{b}: {c} ({d}%)' },
            legend: { bottom: 0, textStyle: { fontSize: 11 } },
            series: [{
              name: chart.title,
              type: 'pie',
              radius: ['30%', '58%'],
              center: ['50%', '46%'],
              data: chart.data,
              label: { formatter: '{b}\n{c} ({d}%)', fontSize: 11 },
            }],
          };
        } else {
          option = {
            tooltip: { trigger: 'axis' },
            grid: { left: 10, right: 30, top: 20, bottom: 10, containLabel: true },
            xAxis: { type: 'value', name: chart.value_label },
            yAxis: { type: 'category', data: chart.data.map(d => d.name), inverse: true },
            series: [{
              type: 'bar',
              data: chart.data.map(d => d.value),
              itemStyle: { color: '#10b981' },
              label: { show: true, position: 'right' },
              barMaxWidth: 26,
            }],
          };
        }
        instance.setOption(option);
        instance.resize();
      });
    },

    renderAllCharts() {
      const c = this.currentChat;
      (c.messages || []).forEach(m => {
        if (m.table && m.table.chart && m.table.chart.dom_id) {
          this.renderChart(m.table.chart);
        }
      });
    },

    renderOverviewChart() {
      const el = document.getElementById('ovStatusChart');
      if (!el || typeof echarts === 'undefined') return;
      let instance = echarts.getInstanceByDom(el);
      if (!instance) instance = echarts.init(el);
      const data = (this.stats && this.stats.statusCounts) || [];
      const colors = {
        '待配送': '#b6c4d2', '已取餐': '#9cc9ef', '已交接': '#5ba4e5',
        '校内运输中': '#3b82c4', '已达楼下站点': '#1f4e79', '配送中': '#7bb8ea',
        '已到寝完成': '#2f9e72', '异常': '#cc5a4f', '已取消': '#cbd5e1',
      };
      const option = {
        tooltip: { trigger: 'item', formatter: '{b}: {c} 单 ({d}%)' },
        legend: {
          bottom: 0, left: 'center', icon: 'circle', itemWidth: 8, itemHeight: 8,
          itemGap: 12, type: 'scroll', textStyle: { fontSize: 11, color: '#4a5e70' },
        },
        graphic: data.length ? [] : [{
          type: 'text', left: 'center', top: 'middle',
          style: { text: '暂无订单', fill: '#8a9bac', fontSize: 13 },
        }],
        series: [{
          type: 'pie', radius: ['46%', '70%'], center: ['50%', '43%'],
          avoidLabelOverlap: true, minAngle: 3,
          itemStyle: { borderColor: '#fff', borderWidth: 2 },
          label: { show: true, formatter: '{b}\n{c}', fontSize: 11, color: '#4a5e70' },
          labelLine: { length: 6, length2: 6, lineStyle: { color: '#cbd5e1' } },
          data: data.map(d => ({
            name: d.name, value: d.value,
            itemStyle: { color: colors[d.name] || '#5ba4e5' },
          })),
        }],
      };
      instance.setOption(option, true);
      instance.resize();
    },

    resizeCharts() {
      if (typeof echarts === 'undefined') return;
      document.querySelectorAll('.chat-chart').forEach(el => {
        const instance = echarts.getInstanceByDom(el);
        if (instance) instance.resize();
      });
      const ovEl = document.getElementById('ovStatusChart');
      if (ovEl) {
        const instance = echarts.getInstanceByDom(ovEl);
        if (instance) instance.resize();
      }
    },

    scrollChat() {
      this.$nextTick(() => {
        const el = this.$refs.chatMessages;
        if (el) el.scrollTop = el.scrollHeight;
      });
    },

    async submitLogin() {
      const phone = this.authForm.phone.trim();
      if (!phone) { alert('请输入手机号'); return; }
      if (!/^\d{11}$/.test(phone)) { alert('手机号必须为 11 位数字'); return; }
      if (!this.authForm.password) { alert('请输入密码'); return; }
      const user = await this.api('POST', '/api/auth/login', {
        phone: phone,
        password: this.authForm.password,
      });
      this._enter(user);
    },

    async submitRegister() {
      const name = this.authForm.name.trim();
      const phone = this.authForm.phone.trim();
      const email = this.authForm.email.trim();
      if (!name || !phone || !email) {
        alert('姓名、手机号、邮箱均需填写'); return;
      }
      if (!/^\d{11}$/.test(phone)) { alert('手机号必须为 11 位数字'); return; }
      if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) { alert('邮箱格式不正确'); return; }
      if (!/^[A-Za-z0-9]{6,12}$/.test(this.authForm.password)) {
        alert('密码需为 6-12 位，且只能包含大小写字母和数字');
        return;
      }
      const user = await this.api('POST', '/api/auth/register', {
        name: name,
        phone: phone,
        email: email,
        password: this.authForm.password,
        role: this.authForm.role,
      });
      this._enter(user);
    },

    _enter(user) {
      if (!user || !user.id) { alert(user && user.detail ? user.detail : '操作失败'); return; }
      this.me = user;
      this.token = user.token || this.token || '';
      this.authed = true;
      this.currentRole = user.role;
      const role = this.roles.find(r => r.id === user.role);
      if (role && role.tabs.length) this.switchTab(role.tabs[0]);
    },

    logout() {
      this.authed = false;
      this.me = null;
      this.token = '';
      this.currentRole = '';
      this.authForm = { name: '', phone: '', email: '', password: '', role: 'driver' };
      this.authMode = 'login';
      // 退出登录时清空各角色会话，避免下一位登录者看到上一位的对话
      this.chats = {
        admin: { thread_id: '', messages: [] },
        driver: { thread_id: '', messages: [] },
        station: { thread_id: '', messages: [] },
        student: { thread_id: '', messages: [] },
      };
      this.chat.input = '';
    },

    initProfile() {
      if (this.me) {
        this.profile.info.name = this.me.name;
        this.profile.info.email = this.me.email || '';
        this.profile.info.dorm_building = this.me.dorm_building || '';
        this.profile.info.dorm_room = this.me.dorm_room || '';
      }
    },

    async changePassword() {
      const p = this.profile.pw;
      if (!p.old || !p.new1) { alert('请填写旧密码和新密码'); return; }
      if (p.new1 !== p.new2) { alert('两次输入的新密码不一致'); return; }
      if (!/^[A-Za-z0-9]{6,12}$/.test(p.new1)) { alert('新密码需为 6-12 位，且只能包含大小写字母和数字'); return; }
      const r = await this.api('POST', '/api/auth/change-password', {
        phone: this.me.phone, role: this.me.role, old_password: p.old, new_password: p.new1,
      });
      if (r && r.detail) { alert(r.detail); return; }
      alert('密码修改成功');
      this.profile.pw = { old: '', new1: '', new2: '' };
    },

    async sendProfileCode() {
      const email = this.profile.info.email.trim();
      if (!email) { alert('请先填写新邮箱'); return; }
      if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) { alert('邮箱格式不正确'); return; }
      const r = await this.api('POST', '/api/auth/send-code', { email });
      if (r && r.detail) { alert(r.detail); return; }
      alert('验证码已发送，请查收邮箱');
    },

    async saveProfile() {
      const info = this.profile.info;
      if (!info.password) { alert('请输入当前密码'); return; }
      const emailChanged = info.email.trim() !== (this.me.email || '');
      if (emailChanged && !info.code) { alert('修改邮箱需填写邮箱验证码'); return; }
      const r = await this.api('POST', '/api/auth/update-profile', {
        phone: this.me.phone, role: this.me.role, password: info.password,
        name: info.name, email: info.email.trim(), email_code: info.code,
        dorm_building: info.dorm_building, dorm_room: info.dorm_room,
      });
      if (r && r.detail) { alert(r.detail); return; }
      this.me = r;
      this.token = r.token || this.token;
      alert('信息已更新');
      this.profile.info = { name: this.me.name, email: this.me.email || '', password: '', code: '' };
    },

    async switchRoleByPwd() {
      const pwd = this.profile.switch.password;
      if (!pwd) { alert('请输入要切换到的角色的密码'); return; }
      const user = await this.api('POST', '/api/auth/login', { phone: this.me.phone, password: pwd });
      if (!user || !user.id) { alert(user && user.detail ? user.detail : '切换失败'); return; }
      if (user.role === this.me.role) { alert('该密码对应的是当前角色'); this.profile.switch.password = ''; return; }
      this._enter(user);
      this.profile.switch.password = '';
    },

    openForgot() {
      this.forgot = { show: true, email: '', code: '', role: 'student', password: '' };
    },

    closeForgot() { this.forgot.show = false; },

    async sendForgotCode() {
      const email = this.forgot.email.trim();
      if (!email) { alert('请填写邮箱'); return; }
      if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) { alert('邮箱格式不正确'); return; }
      const r = await this.api('POST', '/api/auth/send-code', { email });
      if (r && r.detail) { alert(r.detail); return; }
      alert('验证码已发送，请查收邮箱');
    },

    async submitResetPassword() {
      const f = this.forgot;
      const email = f.email.trim();
      if (!email) { alert('请填写邮箱'); return; }
      if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) { alert('邮箱格式不正确'); return; }
      if (!/^[A-Za-z0-9]{6,12}$/.test(f.password)) { alert('新密码需为 6-12 位，且只能包含大小写字母和数字'); return; }
      const r = await this.api('POST', '/api/auth/reset-password', {
        email: email, code: f.code, role: f.role, new_password: f.password,
      });
      if (r && r.detail) { alert(r.detail); return; }
      alert('密码已重置，请用新密码登录');
      this.closeForgot();
    },

    async loadPeople() {
      const list = await this.api('GET', '/api/admin/users');
      this.people.list = Array.isArray(list) ? list : [];
    },

    filteredPeople() {
      const k = (this.people.keyword || '').trim();
      if (!k) return this.people.list;
      return this.people.list.filter(u =>
        (u.name || '').includes(k) || (u.phone || '').includes(k) || (u.email || '').includes(k)
      );
    },

    async openUserDetail(u) {
      const detail = await this.api('GET', '/api/admin/users/' + u.id);
      if (detail && detail.detail) { alert(detail.detail); return; }
      // 兜底：浏览器自动填充有时会绕过 autocomplete=off 把当前登录者手机号
      // 写进搜索框（Chrome 按 placeholder 文本做字段启发式，判为「电话号码类」）。
      // 只在污染值恰好等于当前登录者手机号/邮箱时清空，不影响管理员自己输入的搜索词。
      this.clearAutofilledKeyword();
      this.people.detail = detail;
      this.people.orders = await this.api('GET', '/api/admin/users/' + u.id + '/orders');
      this.people.resetRole = '';
      this.people.resetPwd = '';
    },

    // 清除浏览器自动填充污染的搜索关键词。
    // 判定条件严格：仅当搜索框内容与当前登录者手机号或邮箱完全相等时清除，
    // 避免误删管理员自己输入的搜索词。
    clearAutofilledKeyword() {
      const k = (this.people.keyword || '').trim();
      if (!k) return;
      const my = this.me || {};
      const polluted = [my.phone, my.email].filter(Boolean).map(v => String(v).trim());
      if (polluted.includes(k)) {
        this.people.keyword = '';
      }
    },

    closeUserDetail() {
      this.people.detail = null;
      this.people.orders = [];
    },

    async adminResetPassword() {
      const d = this.people.detail;
      if (!d) return;
      if (!this.people.resetRole) { alert('请选择要重置的角色'); return; }
      if (!/^[A-Za-z0-9]{6,12}$/.test(this.people.resetPwd)) { alert('新密码需为 6-12 位，且只能包含大小写字母和数字'); return; }
      const r = await this.api('POST', '/api/admin/users/' + d.id + '/reset-password', {
        role: this.people.resetRole, new_password: this.people.resetPwd,
      });
      if (r && r.detail) { alert(r.detail); return; }
      alert('密码已重置');
      this.people.resetRole = '';
      this.people.resetPwd = '';
    },

    async removeUserRole(role) {
      const d = this.people.detail;
      if (!d) return;
      const okUnbind = await this.uiConfirm(
        '解绑后该用户将失去「' + this.roleName(role) + '」身份，但账号与其他身份保留。',
        { title: '解绑该身份？', okText: '解绑' });
      if (!okUnbind) return;
      const r = await this.api('DELETE', '/api/admin/users/' + d.id + '/credentials/' + role);
      if (r && r.detail) { alert(r.detail); return; }
      await this.openUserDetail(d);
      this.loadPeople();
    },

    async deleteUser(u) {
      const okDel = await this.uiConfirm(
        '将删除「' + u.name + '」（' + u.phone + '）的所有身份与关联数据，此操作不可恢复。',
        { title: '注销该用户？', okText: '确认注销', type: 'error' });
      if (!okDel) return;
      const r = await this.api('DELETE', '/api/admin/users/' + u.id);
      if (r && r.detail) { alert(r.detail); return; }
      this.closeUserDetail();
      this.loadPeople();
    },

    async deleteAccount() {
      const pwd = this.profile.del.password;
      if (!pwd) { alert('请输入当前身份的密码以确认注销'); return; }
      const okSelf = await this.uiConfirm(
        '你的所有身份与关联数据将被删除，此操作不可恢复。',
        { title: '注销你的账号？', okText: '确认注销', type: 'error' });
      if (!okSelf) return;
      const r = await this.api('DELETE', '/api/auth/account', { password: pwd });
      if (r && r.detail) { alert(r.detail); return; }
      alert('账号已注销');
      this.logout();
    },

    viewUserOrderTrack(orderNo) {
      this.closeUserDetail();
      this.trackOrderNo = orderNo;
      this.current = 'tracking';
      this.loadTrajectory();
    },

    async loadAll() {
      await Promise.all([this.loadMeta(), this.loadStats(), this.loadOrders(), this.refreshNotifications(), this.loadAnomalies()]);
    },

    async api(method, url, body) {
      const opt = { method, headers: {} };
      if (this.token) opt.headers['X-Auth-Token'] = this.token;
      if (body) { opt.headers['Content-Type'] = 'application/json'; opt.body = JSON.stringify(body); }
      let r;
      try {
        r = await fetch(url, opt);
      } catch (e) {
        return { detail: '网络请求失败，请确认服务正在运行' };
      }
      const text = await r.text();
      let data = null;
      try { data = text ? JSON.parse(text) : null; } catch (e) { data = null; }
      if (r.ok) return data;
      let detail = (data && data.detail) ? data.detail : null;
      if (!detail) {
        const snippet = (text || '').replace(/\s+/g, ' ').trim().slice(0, 200);
        detail = snippet
          ? `服务异常（HTTP ${r.status}）：${snippet}`
          : `请求失败（HTTP ${r.status} ${r.statusText}）`;
      }
      return { detail: detail, status: r.status };
    },


    getLocation() {
      return new Promise((resolve) => {
        if (!navigator.geolocation || !navigator.geolocation.getCurrentPosition) { resolve(null); return; }
        let done = false;
        const finish = (v) => { if (!done) { done = true; resolve(v); } };
        const timer = setTimeout(() => finish(null), 10000);
        try {
          navigator.geolocation.getCurrentPosition(
            (pos) => { clearTimeout(timer); finish({ longitude: pos.coords.longitude, latitude: pos.coords.latitude, accuracy: pos.coords.accuracy }); },
            () => { clearTimeout(timer); finish(null); },
            { enableHighAccuracy: false, timeout: 6000, maximumAge: 30000 }
          );
        } catch (e) {
          clearTimeout(timer);
          finish(null);
        }
      });
    },

    /* ---------- 位置心跳：配送侧每 5 秒自动定位，替代手动上报 ---------- */
    syncTwinBuilding() {
      if (this.currentRole === 'station' && this.me && this.me.dorm_building) {
        this.twinBuilding = this.me.dorm_building;
      }
    },

    startPingLoop() {
      if (this._pingTimer) return;
      this._pingTimer = setInterval(() => this.pingActiveOrders(), 5000);
      setTimeout(() => this.pingActiveOrders(), 800);
    },

    stopPingLoop() {
      if (this._pingTimer) { clearInterval(this._pingTimer); this._pingTimer = null; }
    },

    async pingActiveOrders() {
      if (!this.authed || !this.me || this.currentRole === 'student') return;
      const active = (this.orders || []).filter(
        o => o.rider_user_id === this.me.id && ['delivered', 'cancelled'].indexOf(o.status) === -1
      );
      if (!active.length) return;
      if (this._pinging) return;
      this._pinging = true;
      try {
        const loc = await this.getLocation();
        if (!loc) return;
        for (const o of active) {
          await this.api('POST', '/api/tracking/' + o.id + '/ping', {
            latitude: loc.latitude,
            longitude: loc.longitude,
            accuracy: loc.accuracy || null,
            source: 'browser',
          });
        }
      } finally {
        this._pinging = false;
      }
    },

    async loadMeta() { this.meta = await this.api('GET', '/api/meta'); },

    async loadStats() {
      const raw = await this.api('GET', '/api/orders');
      const orders = Array.isArray(raw) ? raw : [];
      const transitions = ['handover', 'in_campus', 'arrived_site', 'dorm_delivery'];
      const statusOrder = ['pending', 'picked', 'handover', 'in_campus', 'arrived_site', 'dorm_delivery', 'delivered', 'abnormal', 'cancelled'];
      const counts = {};
      orders.forEach(o => { counts[o.status] = (counts[o.status] || 0) + 1; });
      this.stats = {
        total: orders.length,
        in_transit: orders.filter(o => transitions.includes(o.status)).length,
        delivered: orders.filter(o => o.status === 'delivered').length,
        abnormal: orders.filter(o => o.status === 'abnormal').length,
        statusCounts: statusOrder
          .filter(k => counts[k])
          .map(k => ({ name: orderLabels[k] || k, value: counts[k] })),
      };
      this.$nextTick(() => this.renderOverviewChart());
    },

    onOrderKeywordInput() {
      this.orderSuggestOpen = true;
      this.orderSuggestIndex = this.orderSuggestions.length ? 0 : -1;
      /* 清空搜索（点 × 或删光）时回到全部订单，不停在结果页 */
      clearTimeout(this._kwTimer);
      if (!this.orderFilter.keyword.trim()) {
        this._kwTimer = setTimeout(() => this.loadOrders(), 220);
      }
    },

    orderSuggestMove(step) {
      const n = this.orderSuggestions.length;
      if (!n) return;
      this.orderSuggestOpen = true;
      this.orderSuggestIndex = (this.orderSuggestIndex + step + n) % n;
    },

    pickOrderSuggestion(s) {
      this.orderFilter.keyword = s.order_no;
      this.orderSuggestOpen = false;
      this.orderSuggestIndex = -1;
      this.loadOrders();
    },

    async loadOrders() {
      const q = new URLSearchParams();
      if (this.orderFilter.status) q.set('status', this.orderFilter.status);
      if (this.orderFilter.keyword) q.set('keyword', this.orderFilter.keyword);
      const r = await this.api('GET', '/api/orders?' + q.toString());
      this.orders = Array.isArray(r) ? r : [];
      this.loadStats();
    },

    async refreshNotifications() {
      const hist = await this.api('GET', '/api/notifications/history?limit=50');
      this.notifications = Array.isArray(hist) ? hist : [];
      const r = await this.api('GET', '/api/notifications/unread-count');
      if (r && typeof r.count === 'number') this.unreadTotal = r.count;
    },

    filteredNotifications() {
      if (this.notificationFilter === 'unread') {
        return this.notifications.filter(n => !n.is_read);
      }
      return this.notifications;
    },

    notifCategory(n) {
      const t = (n && n.event_type) || '';
      if (t === 'risk_alert') return 'risk';
      if (['anomaly_report', 'anomaly_handling', 'compensation'].includes(t)) return 'anomaly';
      if (['order_created', 'order_progress', 'photo_audit'].includes(t)) return 'flow';
      const title = (n && n.title) || '';
      // 风险优先判定：「高风险订单预警」既含「订单」也含「风险」，必须先判风险
      if (/风险|预警/.test(title)) return 'risk';
      if (/异常|补偿|核查|处理|上报/.test(title)) return 'anomaly';
      if (/订单|配送|进度|照片|录入/.test(title)) return 'flow';
      return 'other';
    },

    switchChatPanel(panel) {
      this.chat.panel = panel;
      if (panel === 'chat') {
        this.loadChatThreads();
        this.loadChatContacts();
      }
    },

    /* 兼容旧入口：从联系人卡片打开会话 */
    async openContactChat(c) {
      await this.selectContact(c);
    },

    async loadChatThreads() {
      const list = await this.api('GET', '/api/chats/threads');
      this.chat.threads = Array.isArray(list) ? list : [];
    },

    async loadChatContacts() {
      const list = await this.api('GET', '/api/chats/contacts');
      this.chat.contacts = Array.isArray(list) ? list : [];
    },

    async openChat(thread) {
      this.chat.activeId = thread.id;
      const list = await this.api('GET', '/api/chats/threads/' + thread.id + '/messages');
      this.chat.messages = Array.isArray(list) ? list : [];
      await this.loadChatThreads();
    },

    async sendPmChat() {
      const text = (this.chat.draft || '').trim();
      if (!text || !this.chat.peer) return;
      const tid = await this.ensureThread();
      if (!tid) return;
      const r = await this.api('POST', '/api/chats/threads/' + tid + '/messages', { content: text });
      if (r && r.detail) { alert(r.detail); return; }
      this.chat.draft = '';
      if (r && r.id) {
        this.chat.messages.push(r);
        this.$nextTick(() => this.scrollPmToBottom());
      }
      await this.loadChatContacts();
      await this.loadChatThreads();
    },

    async startChat() {
      const peer = this.chat.peer;
      if (!peer) { alert('请选择联系人'); return; }
      const r = await this.api('POST', '/api/chats/threads', {
        receiver_user_id: peer.id, content: (this.chat.draft || '').trim(),
      });
      if (r && r.detail) { alert(r.detail); return; }
      this.chat.draft = '';
      this.chat.peer = null;
      await this.loadChatThreads();
      if (r && r.id) await this.openChat(r);
    },

    /* 点联系人：已有会话则载入消息，否则清空待发 */
    async selectContact(c) {
      if (!c) return;
      this.chat.peer = c;
      this.chat.draft = '';
      if (c.thread_id) {
        this.chat.activeId = c.thread_id;
        const list = await this.api('GET', '/api/chats/threads/' + c.thread_id + '/messages');
        this.chat.messages = Array.isArray(list) ? list : [];
        this.$nextTick(() => this.scrollPmToBottom());
        // 已读后刷新联系人（未读数归零）
        await this.loadChatContacts();
        await this.loadChatThreads();
      } else {
        this.chat.activeId = null;
        this.chat.messages = [];
      }
    },

    /* 从联系人列表移除（隐藏）；有新订单往来后会自动回来 */
    async removeContact(c) {
      if (!c) return;
      const ok = await this.uiConfirm(
        `「${c.name}」将从联系人列表移除。\n历史消息会保留，之后有新订单往来时会自动恢复。`,
        { title: '移除该联系人？', okText: '移除' });
      if (!ok) return;
      const r = await this.api('DELETE', '/api/chats/contacts/' + c.id);
      if (r && r.detail) { alert(r.detail); return; }
      if (this.chat.peer && this.chat.peer.id === c.id) {
        this.chat.peer = null;
        this.chat.activeId = null;
        this.chat.messages = [];
      }
      await this.loadChatContacts();
    },

    scrollPmToBottom() {
      const el = this.$refs.pmMsgs;
      if (el) el.scrollTop = el.scrollHeight;
    },

    /* 无会话时首次发送 → 先建会话再发 */
    async ensureThread() {
      if (this.chat.activeId) return this.chat.activeId;
      const peer = this.chat.peer;
      if (!peer) return null;
      const r = await this.api('POST', '/api/chats/threads', {
        receiver_user_id: peer.id, content: '',
      });
      if (r && r.detail) { alert(r.detail); return null; }
      if (r && r.id) {
        this.chat.activeId = r.id;
        if (r.peer) this.chat.peer = Object.assign({}, peer, r.peer, { thread_id: r.id });
        return r.id;
      }
      return null;
    },

    /* 时间显示：今天 HH:MM / 昨天 / MM-DD */
    /* 角色短名（全名放 title，避免联系人列表里截断） */
    pmRoleShort(role) {
      const m = {
        '配送车驾驶员': '配送员',
        '楼下站点人员': '站点',
      };
      return m[role] || role || '';
    },

    /* ---------- 美化的提示 / 确认对话框 ---------- */
    uiAlert(message, opts) {
      const o = opts || {};
      const type = o.type || 'info';
      const DEFAULT_TITLE = {
        success: '操作成功', error: '操作失败', warn: '请注意', info: '提示',
      };
      return this.uiOpen({
        type,
        title: o.title || DEFAULT_TITLE[type] || '提示',
        subtitle: o.subtitle || '',
        message: String(message == null ? '' : message),
        okText: o.okText || '知道了',
        cancelText: '',
      }).then(() => true);
    },

    uiConfirm(message, opts) {
      const o = opts || {};
      return this.uiOpen({
        type: o.type || 'warn',
        title: o.title || '请确认',
        subtitle: o.subtitle || '',
        message: String(message == null ? '' : message),
        okText: o.okText || '确定',
        cancelText: o.cancelText || '取消',
      });
    },

    uiOpen(cfg) {
      if (this._uiResolve) { this._uiResolve(false); }
      this.uiDialog = Object.assign(
        { show: true, withInput: false, input: '', inputPlaceholder: '' }, cfg);
      return new Promise((resolve) => { this._uiResolve = resolve; });
    },

    uiDialogClose(ok) {
      this.uiDialog.show = false;
      const r = this._uiResolve;
      this._uiResolve = null;
      if (r) r(ok !== false ? true : false);
    },

    /* 把任意后端 detail 文案按语义着色 */
    uiErr(message, title) {
      return this.uiAlert(message, { type: 'error', title: title || '操作未完成' });
    },

    /* 概览：占比（防止除零） */
    ovPct(n) {
      const total = this.stats.total || 0;
      if (!total) return 0;
      return Math.round((n / total) * 100);
    },

    pmTime(iso) {
      if (!iso) return '';
      const d = new Date(iso);
      if (isNaN(d.getTime())) return '';
      const now = new Date();
      const sameDay = d.toDateString() === now.toDateString();
      if (sameDay) return String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0');
      const y = new Date(now.getTime() - 86400000);
      if (d.toDateString() === y.toDateString()) return '昨天';
      return (d.getMonth() + 1) + '-' + String(d.getDate()).padStart(2, '0');
    },

    pmClock(iso) {
      if (!iso) return '';
      const d = new Date(iso);
      if (isNaN(d.getTime())) return '';
      return String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0');
    },

    /* 相邻消息间隔超过 5 分钟才显示时间分隔 */
    pmShowStamp(idx) {
      const msgs = this.chat.messages || [];
      if (idx === 0) return true;
      const prev = new Date(msgs[idx - 1].created_at).getTime();
      const cur = new Date(msgs[idx].created_at).getTime();
      return (cur - prev) > 5 * 60 * 1000;
    },

    pmStamp(iso) {
      if (!iso) return '';
      const d = new Date(iso);
      if (isNaN(d.getTime())) return '';
      const now = new Date();
      const t = String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0');
      if (d.toDateString() === now.toDateString()) return t;
      return (d.getMonth() + 1) + '月' + d.getDate() + '日 ' + t;
    },

    notifKindName(n) {
      return { anomaly: '异常', flow: '配送', risk: '风险', other: '其他' }[this.notifCategory(n)];
    },

    formatTimeShort(ts) {
      if (!ts) return '';
      const d = new Date(ts);
      if (isNaN(d.getTime())) return ts;
      const p = (v) => String(v).padStart(2, '0');
      return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
    },

    toggleGroup(key) {
      this.notifOpen[key] = !this.notifOpen[key];
    },

    notifHighlights(n) {
      const out = [];
      const c = (n && n.content) || '';
      const risk = c.match(/风险分数\s*(\d+)/);
      if (risk) out.push({ k: '风险系数', v: risk[1] + ' 分' });
      const no = c.match(/FW\d+/);
      if (no) out.push({ k: '订单号', v: no[0] });
      const reason = c.match(/原因[：:]\s*([^；;。]+)/);
      if (reason) {
        const isRisk = this.notifCategory(n) === 'risk';
        out.push({ k: isRisk ? '风险原因' : '异常原因', v: reason[1].trim() });
      }
      return out;
    },

    formatTime(ts) {
      if (!ts) return '';
      const d = new Date(ts);
      if (isNaN(d.getTime())) return ts;
      const p = (v) => String(v).padStart(2, '0');
      return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
    },

    async markNotificationRead(n) {
      if (n.is_read) return;
      n.is_read = true;
      await this.api('POST', '/api/notifications/' + n.id + '/read');
      this.refreshNotifications();
    },

    async markAllRead() {
      const res = await this.api('POST', '/api/notifications/read-all');
      if (res && res.detail) { alert('全部标记失败：' + res.detail); return; }
      this.notifications.forEach(n => { n.is_read = true; });
      await this.refreshNotifications();
      const marked = res && typeof res.count === 'number' ? res.count : 0;
      alert('已将 ' + marked + ' 条通知标记为已读');
    },

    async deleteNotification(n) {
      const okDelN = await this.uiConfirm('删除后该通知不再显示。',
        { title: '删除这条通知？', okText: '删除' });
      if (!okDelN) return;
      await this.api('DELETE', '/api/notifications/' + n.id);
      this.notifications = this.notifications.filter(x => x.id !== n.id);
      this.refreshNotifications();
    },

    async loadNewOrderDir() {
      const r = await this.api('GET', '/api/orders/directory');
      if (r && !r.detail) this.newOrderDir = r;
    },

    noBuildingCount(b) {
      return (this.newOrderDir.people || []).filter(p => p.building === b).length;
    },

    pickPerson(p) {
      this.newOrder.customer_name = p.name;
      if (p.building) this.newOrder.dorm_building = p.building;
      if (p.room) this.newOrder.dorm_room = p.room;
      this.noField = '';
    },

    pickBuilding(b) {
      this.newOrder.dorm_building = b;
      this.noField = '';
    },

    pickRoom(r) {
      this.newOrder.dorm_room = r;
      this.noField = '';
    },

    openCreate() {
      this.showCreate = true;
      this.noField = '';
      this.loadNewOrderDir();
      this.tryAutoLocate();
    },

    async tryAutoLocate() {
      if (this.locating) return;
      this.locating = true;
      const loc = await this.getLocation();
      this.locating = false;
      if (!this.showCreate) return;
      if (loc) {
        this.newOrder.longitude = Number(loc.longitude).toFixed(6);
        this.newOrder.latitude = Number(loc.latitude).toFixed(6);
        this.locHint = '';
      } else if (!String(this.newOrder.longitude || '').trim() && !String(this.newOrder.latitude || '').trim()) {
        /* 定位失败不弹窗打断录入：只给一条轻提示，经纬度留空也能保存 */
        this.locHint = '未能自动定位（需 HTTPS 或已授权定位），可手动填写经纬度；留空也能直接保存。';
      }
    },

    async createOrder() {
      const payload = { ...this.newOrder };
      const rawLng = String(this.newOrder.longitude || '').trim();
      const rawLat = String(this.newOrder.latitude || '').trim();
      if (rawLng || rawLat) {
        const lng = parseFloat(rawLng);
        const lat = parseFloat(rawLat);
        if (!Number.isFinite(lng) || !Number.isFinite(lat)) {
          alert('经纬度格式不正确，请填写数字（如 103.88 / 30.78），或清空后直接保存');
          return;
        }
        payload.longitude = lng;
        payload.latitude = lat;
      } else {
        delete payload.longitude;
        delete payload.latitude;
      }
      try {
        const res = await this.api('POST', '/api/orders', payload);
        if (res && res.detail) { alert(res.detail); return; }
      } catch (e) {
        alert('保存失败：' + (e && e.message ? e.message : '网络或服务异常'));
        return;
      }
      this.showCreate = false;
      this.newOrder = { order_no: '', customer_name: '', dorm_building: '', dorm_room: '', vendor_name: '', food_items: '', source: 'manual', longitude: '', latitude: '' };
      this.loadOrders();
    },

    /* 哪些目标状态必须带照片（与后端 PHOTO_REQUIRED_NODES 保持一致） */
    photoRequiredFor(status) {
      return status === 'handover' || status === 'dorm_delivery';
    },

    photoRequiredLabel(status) {
      return status === 'handover' ? '校外交接' : '到寝交付';
    },

    /* 当前推进目标状态（用于界面提示） */
    nextStatusOf(o) {
      if (!o) return '';
      const idx = statusFlow.indexOf(o.status);
      if (idx < 0 || idx >= statusFlow.length - 1) return '';
      return statusFlow[idx + 1];
    },

    async advanceOrder(o) {
      this.openGps(o, true);
    },

    reportLocation(o) {
      this.openGps(o, false);
    },

    openGps(o, advance) {
      this.gps.order = o;
      this.gps.advance = advance;
      this.gps.longitude = (o.longitude != null) ? o.longitude : '';
      this.gps.latitude = (o.latitude != null) ? o.latitude : '';
      this.gps.photoBase64 = '';
      this.gps.photoPreview = '';
      this.gps.photoName = '';
      this.gps.photoExt = 'png';
      this.gps.locationSource = 'manual';
      this.gps.indoorBuilding = '';
      this.gps.indoorFloor = '';
      this.gps.indoorRoom = '';
      this.gps.spaceFloors = [];
      this.gps.spaceRooms = [];
      this.gps.show = true;
      this.$nextTick(() => {
        this.initGpsMap();
        this.loadSpaceBuildings();
      });
    },

    async loadSpaceBuildings() {
      const list = await this.api('GET', '/api/spaces/buildings');
      this.gps.spaceBuildings = Array.isArray(list) ? list : [];
    },

    async onIndoorBuilding() {
      this.gps.indoorFloor = '';
      this.gps.indoorRoom = '';
      this.gps.spaceFloors = [];
      this.gps.spaceRooms = [];
      if (!this.gps.indoorBuilding) return;
      const floors = await this.api(
        'GET', '/api/spaces/buildings/' + encodeURIComponent(this.gps.indoorBuilding) + '/floors'
      );
      this.gps.spaceFloors = Array.isArray(floors) ? floors : [];
    },

    async onIndoorFloor() {
      this.gps.indoorRoom = '';
      this.gps.spaceRooms = [];
      if (!this.gps.indoorBuilding || !this.gps.indoorFloor) return;
      const rooms = await this.api(
        'GET',
        '/api/spaces/buildings/' + encodeURIComponent(this.gps.indoorBuilding) +
        '/floors/' + this.gps.indoorFloor + '/rooms'
      );
      this.gps.spaceRooms = Array.isArray(rooms) ? rooms : [];
    },

    /* 打开三维室内图：把凭据与定位上下文带过去，否则新窗口拿不到登录态。
       必须**同步**调用 window.open —— 一旦前面 await 过任何请求，
       浏览器会把这次 open 当成非用户手势触发的弹窗而拦截。
       楼层按房号规则推算（房号 = 楼栋1位 + 层1位 + 序号2位），不额外发请求。
       token 走 URL 参数是权衡后的做法（本地演示系统），
       三维图页面读取后会立即从地址栏抹掉，不留在浏览器历史里。 */
    /* 室内图：按角色决定楼栋，并把该楼所有待送寝室带过去批量高亮。
       订单推进到寝后，三维页会轮询 /api/orders/pending-rooms 自动取消高亮。 */
    async openSpaceTwin(order) {
      const me = this.me || {};
      const building = this.currentRole === 'station'
        ? (me.dorm_building || this.twinBuilding || '致远居6栋')
        : (this.twinBuilding || '致远居6栋');

      if (String(building).indexOf('6栋') === -1) {
        this.uiAlert(
          '目前只完成了「致远居 6 栋」的室内模型（依据现场疏散图实测）。\n' +
          '「' + building + '」尚未采样建模，暂时无法查看室内图；\n' +
          '该楼栋请依据「楼栋 + 楼层 + 寝室号」送到位，并在送达后上传照片验收。',
          { type: 'warn', title: '该楼栋模型尚未建立' }
        );
        return;
      }

      /* 该楼栋所有未送达订单的寝室号（批量高亮） */
      let rooms = [];
      try {
        const r = await this.api('GET', '/api/orders/pending-rooms?building=' + encodeURIComponent(building));
        if (r && Array.isArray(r.rooms)) rooms = r.rooms;
      } catch (e) { /* 拿不到就只开图，不阻塞 */ }

      const qs = new URLSearchParams({
        token: this.token || '',
        building: building,
        floor: '5',
      });
      if (rooms.length) qs.set('rooms', rooms.join(','));
      if (order && order.dorm_room) qs.set('room', String(order.dorm_room));

      const url = '/space-twin?' + qs.toString();
      const win = window.open(url, '_blank');
      if (!win) location.href = url + '&from=system';
    },

    gpsPhotoPick(e) {
      const file = e.target.files[0];
      if (!file) return;
      const reader = new FileReader();
      reader.onload = () => {
        this.gps.photoBase64 = reader.result.split(',')[1] || '';
        this.gps.photoPreview = reader.result;
        this.gps.photoName = file.name;
        const type = file.type || '';
        this.gps.photoExt = type.includes('jpeg') ? 'jpg' : type.includes('webp') ? 'webp' : 'png';
      };
      reader.readAsDataURL(file);
      e.target.value = '';
    },

    gpsPhotoClear() {
      this.gps.photoBase64 = '';
      this.gps.photoPreview = '';
      this.gps.photoName = '';
    },

    initGpsMap() {
      const el = document.getElementById('gps-map');
      if (!el) return;
      if (typeof AMap === 'undefined') {
        el.innerHTML = '<div style="padding:40px;text-align:center;color:#64748b;">地图 SDK 未加载，请手动输入经纬度</div>';
        return;
      }

      const hasLoc = (this.gps.longitude !== '' && this.gps.latitude !== '');
      const center = hasLoc ? [parseFloat(this.gps.longitude), parseFloat(this.gps.latitude)] : [103.881499, 30.787709];
      if (this._gpsMap) { this._gpsMap.destroy(); this._gpsMap = null; this._gpsMarker = null; }
      this._gpsMap = new AMap.Map('gps-map', { zoom: 17, center });
      if (hasLoc) this._gpsMarker = new AMap.Marker({ position: center, map: this._gpsMap });
      this._gpsMap.on('click', (e) => {
        const lng = e.lnglat.getLng();
        const lat = e.lnglat.getLat();
        this.gps.longitude = lng.toFixed(6);
        this.gps.latitude = lat.toFixed(6);
        this.gps.locationSource = 'manual';
        if (this._gpsMarker) this._gpsMarker.remove();
        this._gpsMarker = new AMap.Marker({ position: [lng, lat], map: this._gpsMap });
      });
    },

    async gpsUseBrowser() {
      const loc = await this.getLocation();
      if (loc) {
        this.gps.longitude = loc.longitude;
        this.gps.latitude = loc.latitude;
        this.gps.locationSource = 'browser';
        if (this._gpsMap) {
          this._gpsMap.setCenter([loc.longitude, loc.latitude]);
          if (this._gpsMarker) this._gpsMarker.remove();
          this._gpsMarker = new AMap.Marker({ position: [loc.longitude, loc.latitude], map: this._gpsMap });
        }
      } else {
        alert('自动定位失败（HTTP 环境限制），请点击地图落点或手动输入经纬度');
      }
    },

    gpsCancel() {
      this.gps.show = false;
      this.gps.photoBase64 = '';
      this.gps.photoPreview = '';
      this.gps.photoName = '';
      if (this._gpsMap) { this._gpsMap.destroy(); this._gpsMap = null; this._gpsMarker = null; }
    },

    async gpsConfirm() {
      const lng = parseFloat(this.gps.longitude);
      const lat = parseFloat(this.gps.latitude);
      if (!Number.isFinite(lng) || !Number.isFinite(lat)) {
        alert('请点击地图落点或输入有效经纬度');
        return;
      }
      const o = this.gps.order;
      const body = {
        courier_name: this.me ? this.me.name : '',
        longitude: lng,
        latitude: lat,
        location_source: this.gps.locationSource || 'manual',
      };
      if (this.gps.indoorBuilding) {
        body.indoor_building = this.gps.indoorBuilding;
        body.indoor_floor = this.gps.indoorFloor;
        body.indoor_room = this.gps.indoorRoom;
      }
      let nextStatus = o.status;
      if (this.gps.advance) {
        const idx = statusFlow.indexOf(o.status);
        if (idx < 0 || idx >= statusFlow.length - 1) { this.gpsCancel(); return; }
        nextStatus = statusFlow[idx + 1];
      }
      body.status = nextStatus;

      /* 关键节点必须带照片：校外交接 / 到寝交付 */
      const needPhoto = this.gps.advance && this.photoRequiredFor(nextStatus);
      const photoBase64 = this.gps.photoBase64;
      if (needPhoto && !photoBase64) {
        this.uiAlert('「' + this.photoRequiredLabel(nextStatus) + '」必须上传现场照片才能推进',
          { type: 'warn', title: '需要照片' });
        return;
      }

      if (!this.gps.advance) body.location_only = true;
      if (photoBase64) {
        body.photo_base64 = photoBase64;
        body.photo_ext = this.gps.photoExt || 'jpg';
      }

      const res = await this.api('PATCH', `/api/orders/${o.id}/status`, body);
      this.gpsCancel();
      if (res && res.detail) { this.uiErr(res.detail, '推进失败'); return; }
      this.loadOrders();
    },

    async uploadGpsPhoto(orderId, photoBase64, photoExt) {
      const nodes = await this.api('GET', '/api/tracking/' + orderId);
      if (!nodes || !nodes.length || nodes.detail) {
        alert('照片未能关联到节点，请稍后在「照片审核」页上传');
        return;
      }
      const nodeId = nodes[nodes.length - 1].id;
      const res = await this.api('POST', '/api/photos/upload', {
        order_id: orderId, node_id: nodeId, file_base64: photoBase64, file_ext: photoExt || 'png',
      });
      if (res && res.detail) { alert('照片上传失败：' + res.detail); return; }
      this.refreshNotifications();
    },

    viewOrder(o) {
      this.trackOrderNo = o.order_no;
      this.current = 'tracking';
      this.loadTrajectory();
    },

    /* 配送轨迹检索建议：按订单号/用餐人匹配已加载的订单 */
    trackSuggestions() {
      const kw = (this.trackOrderNo || '').trim();
      const list = this.orders || [];
      if (!kw) return list.slice(0, 6).map(o => ({
        no: o.order_no, name: o.customer_name, building: o.dorm_building, room: o.dorm_room,
      }));
      return list.filter(o =>
        (o.order_no || '').indexOf(kw) >= 0 ||
        (o.customer_name || '').indexOf(kw) >= 0
      ).slice(0, 8).map(o => ({
        no: o.order_no, name: o.customer_name, building: o.dorm_building, room: o.dorm_room,
      }));
    },

    pickTrackOrder(s) {
      this.trackOrderNo = s.no;
      this.trackSuggestOpen = false;
      this.loadTrajectory();
    },

    async loadTrajectory() {
      if (!this.trackOrderNo) return;
      const log = await this.api('GET', '/api/tracking/log/' + encodeURIComponent(this.trackOrderNo));
      this.trackLog = (log && log.order) ? log : { order: null, nodes: [], anomalies: [] };
      this.trackPings = [];
      this._trackDot = null;
      if (this.trackLog.order) {
        const pings = await this.api('GET', '/api/tracking/' + this.trackLog.order.id + '/pings?limit=600');
        this.trackPings = Array.isArray(pings) ? pings : [];
        this.$nextTick(() => {
          this.drawTrackMap();
          this.startTrackRefresh();
        });
      }
    },

    /* 订单当前位置：到站后固定在楼下站点，之前跟随最新位置心跳 */
    trackCurrentPoint() {
      const o = this.trackLog.order;
      if (!o) return null;
      const afterSite = ['arrived_site', 'dorm_delivery', 'delivered'].indexOf(o.status) !== -1;
      const nodes = this.trackLog.nodes || [];
      if (afterSite) {
        const site = nodes.filter(n => n.node_type === 'site_arrival' && n.longitude != null).slice(-1)[0]
          || nodes.filter(n => n.longitude != null).slice(-1)[0];
        if (site) return { lng: site.longitude, lat: site.latitude, fixed: true };
      }
      const p = (this.trackPings || []).slice(-1)[0];
      if (p) return { lng: p.lng, lat: p.lat, fixed: false, at: p.at };
      const last = nodes.filter(n => n.longitude != null).slice(-1)[0];
      if (last) return { lng: last.longitude, lat: last.latitude, fixed: false };
      return null;
    },

    /* 实时刷新位置点：每 5 秒拉一次心跳，只移动小点（不重建地图、不画折线） */
    async refreshTrackDot() {
      const o = this.trackLog.order;
      if (!o || !this._trackMap) return;
      try {
        const pings = await this.api('GET', '/api/tracking/' + o.id + '/pings?limit=20');
        this.trackPings = Array.isArray(pings) ? pings : [];
        const cur = this.trackCurrentPoint();
        if (!cur) return;
        if (this._trackDot) {
          this._trackDot.setPosition([cur.lng, cur.lat]);
        } else {
          this.drawTrackMap();
        }
      } catch (e) { /* 忽略瞬时失败，下次再试 */ }
    },

    startTrackRefresh() {
      this.stopTrackRefresh();
      this._trackTimer = setInterval(() => this.refreshTrackDot(), 5000);
    },

    stopTrackRefresh() {
      if (this._trackTimer) { clearInterval(this._trackTimer); this._trackTimer = null; }
    },

    drawTrackMap() {
      const el = document.getElementById('track-map');
      if (!el) return;
      if (typeof AMap === 'undefined') {
        el.innerHTML = '<div style="padding:40px;text-align:center;color:#64748b;">地图 SDK 未加载</div>';
        return;
      }
      if (this._trackMap && this._trackMap.getContainer && this._trackMap.getContainer() !== el) {
        this._trackMap.destroy();
        this._trackMap = null;
      }
      if (!this._trackMap) this._trackMap = new AMap.Map('track-map', {
        zoom: 16,
        center: [103.8834, 30.7877],   // 成都工业学院（郫都校区）
      });
      const map = this._trackMap;
      map.clearMap();

      const nodes = this.trackLog.nodes || [];
      const pings = this.trackPings || [];
      const cur = this.trackCurrentPoint();

      // 3. 节点标记
      nodes.filter(n => n.longitude != null).forEach(n => {
        new AMap.Marker({
          position: [n.longitude, n.latitude], map,
          content: '<div style="background:#0ea5e9;color:#fff;font-size:11px;padding:2px 6px;'
            + 'border-radius:3px;white-space:nowrap;">' + (n.node_label || '') + '</div>',
        });
      });

      // 4. 当前位置（单点，实时刷新时只移动它，不重建地图）
      if (this._trackDot) { this._trackDot.remove(); this._trackDot = null; }
      if (cur) {
        const color = cur.fixed ? '#10b981' : '#ef4444';
        this._trackDot = new AMap.Marker({
          position: [cur.lng, cur.lat], map, zIndex: 200,
          content: '<div style="width:16px;height:16px;background:' + color
            + ';border:3px solid #fff;border-radius:50%;box-shadow:0 0 8px rgba(0,0,0,.45);"></div>',
        });
      }

      if (nodes.filter(n => n.longitude != null).length || cur) {
        map.setFitView();
      } else {
        map.setCenter([103.8834, 30.7877]);
        map.setZoom(16);
      }
    },

    trackPosLabelText() {
      const cur = this.trackCurrentPoint();
      if (!cur) return '暂无定位';
      if (cur.fixed) return '已到楼下站点 · 位置固定';
      return '运输车实时位置 ' + Number(cur.lng).toFixed(5) + ', ' + Number(cur.lat).toFixed(5);
    },

    onFilePick(e) {
      const file = e.target.files[0];
      if (!file) return;
      const reader = new FileReader();
      reader.onload = () => {
        this.photoBase64 = reader.result.split(',')[1] || '';
        this.photoPreview = reader.result;
      };
      reader.readAsDataURL(file);
    },

    genDemo(type) {
      const c = document.createElement('canvas');
      c.width = 320; c.height = 240;
      const ctx = c.getContext('2d');
      if (type === 'black') {
        ctx.fillStyle = '#000'; ctx.fillRect(0, 0, 320, 240);
      } else if (type === 'noise') {
        const img = ctx.createImageData(320, 240);
        for (let i = 0; i < img.data.length; i += 4) {
          img.data[i] = Math.random() * 255; img.data[i + 1] = Math.random() * 255;
          img.data[i + 2] = Math.random() * 255; img.data[i + 3] = 255;
        }
        ctx.putImageData(img, 0, 0);
      } else if (type === 'blurry') {
        ctx.fillStyle = '#fff'; ctx.fillRect(0, 0, 320, 240);
        ctx.filter = 'blur(14px)';
        ctx.fillStyle = '#888'; ctx.fillRect(60, 80, 200, 80);
        ctx.filter = 'none';
      } else {
        ctx.fillStyle = '#fff'; ctx.fillRect(0, 0, 320, 240);
        ctx.fillStyle = '#dff'; ctx.fillRect(0, 0, 320, 80);
        ctx.fillStyle = '#000'; ctx.font = 'bold 26px sans-serif';
        ctx.fillText('外卖单号 FW2026092901', 20, 120);
        ctx.fillStyle = '#464'; ctx.fillRect(20, 150, 120, 40);
        ctx.fillStyle = '#fff'; ctx.font = '20px sans-serif';
        ctx.fillText('寝室 512', 30, 178);
      }
      this.photoPreview = c.toDataURL('image/png');
      this.photoBase64 = c.toDataURL('image/png').split(',')[1];
    },

    locationSourceName(src) {
      return {
        browser: '浏览器定位',
        manual: '手动选点',
        ip: 'IP 定位',
        gnss: '车端定位',
      }[src] || '手动选点';
    },

    photoStatusText(status) {
      const labels = { passed: '✅ 通过', pending: '⏳ 待人工复核', rejected: '❌ 审核不通过' };
      return labels[status] || status;
    },

    foodText(auditResult) {
      const v = auditResult && auditResult.has_food;
      if (v === true) return '已识别到外卖';
      if (v === false) return '未识别到外卖';
      return '未核验（视觉识别未启用或暂不可用）';
    },

    async loadPhotoNodes() {
      this.photoNodeId = null;
      this.photoNodes = [];
      if (!this.photoOrderId) return;
      const nodes = await this.api('GET', '/api/tracking/' + this.photoOrderId);
      if (nodes && nodes.detail) return;
      this.photoNodes = Array.isArray(nodes) ? nodes : [];
    },

    async uploadPhoto() {
      if (!this.photoOrderId || !this.photoNodeId) { alert('请选择订单和配送节点'); return; }
      if (!this.photoBase64) { alert('请上传或生成图片'); return; }
      const res = await this.api('POST', '/api/photos/upload', {
        order_id: this.photoOrderId,
        node_id: this.photoNodeId,
        file_base64: this.photoBase64,
        file_ext: 'png',
      });
      if (res && res.detail) { alert(res.detail); return; }
      this.photoResult = res;
      this.refreshNotifications();
    },

    switchAnomalyTab(tab) {
      this.anomalyTab = tab;
      if (tab === 'feedback') this.loadFeedback();
      if (tab === 'archive') this.loadArchived();
    },

    /* ISO 时间 → MM-DD HH:MM */
    fmtTime(s) {
      if (!s) return '';
      const t = String(s).replace('T', ' ').slice(5, 16);
      return t || String(s);
    },

    previewPhoto(path) {
      if (!path) return;
      window.open('/static/' + path, '_blank');
    },

    /* ---------- 协商结算 ---------- */
    async openSettle(a) {
      if (a.compensation_granted) {
        this.uiAlert('该异常已于此前结算（' + a.compensation_amount + ' 元），不能重复结算',
          { type: 'warn', title: '已结算' });
        return;
      }
      const r = await this.api('GET', '/api/anomalies/' + a.id + '/settle_parties');
      if (!r || r.detail) { this.uiErr((r && r.detail) || '获取结算信息失败'); return; }
      if (r.settled) {
        this.uiAlert('该异常已结算 ' + r.settled_amount + ' 元，不能重复结算',
          { type: 'warn', title: '已结算' });
        await this.loadAnomalies();
        return;
      }
      const student = (r.parties || []).find(x => x.role === 'student');
      this.settleModal = {
        show: true, anomaly: a, orderNo: r.order_no,
        parties: r.parties || [],
        targetId: student ? student.id : (r.parties[0] ? r.parties[0].id : null),
        penaltyId: null,
        amount: 5,
        note: '',
        submitting: false,
      };
    },

    async submitSettle() {
      const m = this.settleModal;
      if (!m.anomaly) return;
      if (!m.amount || Number(m.amount) <= 0) {
        this.uiAlert('请填写大于 0 的金额', { type: 'warn' });
        return;
      }
      m.submitting = true;
      const r = await this.api('POST', '/api/anomalies/' + m.anomaly.id + '/settle', {
        amount: Number(m.amount),
        target_user_id: m.targetId,
        penalty_user_id: m.penaltyId,
        note: m.note || '',
      });
      m.submitting = false;
      if (r && r.detail) { this.uiErr(r.detail, '结算失败'); return; }
      m.show = false;
      this.uiAlert('已结算 ' + m.amount + ' 元，各方已收到通知与私聊消息',
        { type: 'success', title: '结算完成' });
      await this.loadAnomalies();
    },

    /* ---------- 核查阶段：手动定位问题环节 ---------- */
    onNodeTypeChange(a) {
      const inp = this.caseInputs[a.id] || {};
      if (inp.nodeType !== 'other') inp.nodeCustom = '';
    },

    async submitLocate(a) {
      const inp = this.caseInputs[a.id] || {};
      if (!inp.nodeType) {
        this.uiAlert('请先选择问题环节', { type: 'warn' });
        return;
      }
      if (inp.nodeType === 'other' && !(inp.nodeCustom || '').trim()) {
        this.uiAlert('选择「其他」时请填写具体环节', { type: 'warn' });
        return;
      }
      const r = await this.api('POST', '/api/anomalies/' + a.id + '/locate', {
        node_type: inp.nodeType,
        custom: inp.nodeCustom || '',
      });
      if (r && r.detail) { this.uiErr(r.detail, '定位失败'); return; }
      this.uiAlert('已定位到「' + (r.located_node_label || inp.nodeType) + '」',
        { type: 'success', title: '定位完成' });
      await this.loadAnomalies();
    },

    /* 门禁提示：按当前输入实时判断，和点按钮时后端校验保持一致 */
    frontGate(a) {
      const c = a.case;
      if (!c) return '';
      const inp = this.caseInputs[a.id] || {};
      const has = (v) => (v || '').trim() !== '';
      const needPay = (k) => ['merchant', 'rider', 'station', 'platform'].indexOf(k) >= 0;

      /* 注意：这里判断的是「推进到下一阶段」的条件，不是当前阶段本身 */
      if (c.stage === 'intake') return '';                       // → 核查：无门槛

      if (c.stage === 'verify') {                                // → 处置
        if (!c.located_node_type) return '请先选择问题环节并确认定位';
        if (!has(inp.conclusion)) return '请填写核查结论';
        return '';
      }

      if (c.stage === 'action') {                                // → 结案
        if (!inp.attribution) return '请先选择定责归属';
        if (needPay(inp.attribution) && !c.compensation_granted) {
          return '该定责需要补偿，请先协商结算';
        }
        return '';
      }

      if (c.stage === 'close') {                                 // → 复盘
        return has(inp.summary) ? '' : '请填写结案报告';
      }

      return '';                                                 // 复盘：终态
    },

    attributionLabel(c, key) {
      const o = (c.attribution_options || []).find(x => x.key === key);
      return o ? o.label : key;
    },

    guideOf(c, key) {
      const g = (c.attribution_guide || []).find(x => x.key === key);
      return g || { when: '', evidence: '' };
    },

    needPay(c, key) {
      return ['merchant', 'rider', 'station', 'platform'].indexOf(key) >= 0;
    },

    slaText(min) {
      if (min == null) return '—';
      if (min >= 60) {
        const h = Math.floor(min / 60), m = Math.round(min % 60);
        return h + ' 小时' + (m ? ' ' + m + ' 分' : '');
      }
      return Math.max(0, Math.round(min)) + ' 分钟';
    },

    /* 工单视图：给每条异常挂上 case（阶段条/门槛/SLA） */
    async enrichAnomalyCases() {
      const list = this.anomalies || [];
      for (const a of list) {
        if (a.case) continue;
        const c = await this.api('GET', '/api/anomalies/' + a.id + '/case');
        if (c && !c.detail) {
          a.case = c;
          /* 输入值统一放 caseInputs[id]；已有输入不覆盖，避免重新加载时清掉用户刚填的内容 */
          if (!this.caseInputs[a.id]) {
            this.caseInputs[a.id] = {
              conclusion: c.verify_conclusion || '',
              attribution: c.attribution || '',
              summary: c.close_summary || '',
              nodeType: a.located_node_type || '',
              nodeCustom: a.located_custom || '',
            };
          } else {
            const cur0 = this.caseInputs[a.id];
            if (!cur0.nodeType && a.located_node_type) cur0.nodeType = a.located_node_type;
            if (!cur0.nodeCustom && a.located_custom) cur0.nodeCustom = a.located_custom;
            /* 服务端已有值（如核查结论）时补齐，用户正在编辑的字段不动 */
            const cur = this.caseInputs[a.id];
            if (!cur.conclusion && c.verify_conclusion) cur.conclusion = c.verify_conclusion;
            if (!cur.attribution && c.attribution) cur.attribution = c.attribution;
            if (!cur.summary && c.close_summary) cur.summary = c.close_summary;
          }
        }
      }
    },

    async advanceCase(a) {
      if (!a.case || !a.case.next_stage) return;
      const input = this.caseInputs[a.id] || {};
      const body = {
        to_stage: a.case.next_stage,
        verify_conclusion: input.conclusion || '',
        attribution: input.attribution || '',
        close_summary: input.summary || '',
      };
      const r = await this.api('POST', '/api/anomalies/' + a.id + '/advance', body);
      if (r && r.detail) { this.uiErr(r.detail, '推进失败'); return; }
      a.case = r;
      a.status = r.stage === 'close' || r.stage === 'retro' ? 'resolved' : a.status;
      if (r && r.verify_conclusion) this.caseInputs[a.id].conclusion = r.verify_conclusion;
      if (r && r.attribution) this.caseInputs[a.id].attribution = r.attribution;
      if (r && r.close_summary) this.caseInputs[a.id].summary = r.close_summary;
      /* loadAnomalies 内部已经会重新 enrich，这里不要再调一次，否则重复请求拖慢页面 */
      await this.loadAnomalies();
    },

    /* ---------- 反馈报修 ---------- */
    /* ---------- 归档库 ---------- */
    async loadArchived() {
      const q = new URLSearchParams();
      if (this.archiveGroup) q.set('group', this.archiveGroup);
      if (this.archiveKey) q.set('key', this.archiveKey);
      if (this.archiveKeyword) q.set('keyword', this.archiveKeyword);
      const r = await this.api('GET', '/api/anomalies/archived?' + q.toString());
      this.archiveList = Array.isArray(r) ? r : [];
      const cats = await this.api('GET', '/api/anomalies/archive_categories');
      this.archiveCategories = Array.isArray(cats) ? cats : [];
    },

    pickArchiveCategory(group, key) {
      this.archiveGroup = group || '';
      this.archiveKey = key || '';
      this.loadArchived();
    },

    async archiveCase(a) {
      const note = await this.uiPrompt('归档说明（可留空）', {
        title: '归档卷宗',
        placeholder: '例如：已赔付结案，流程无异议',
        okText: '确认归档',
      });
      if (note === null) return;
      const r = await this.api('POST', '/api/anomalies/' + a.id + '/archive?note=' + encodeURIComponent(note || ''));
      if (r && r.detail) { this.uiErr(r.detail, '归档失败'); return; }
      this.uiAlert('已归档，可在「归档库」按类别查找', { type: 'success', title: '归档完成' });
      await this.loadAnomalies();
    },

    async unarchiveCase(a) {
      const r = await this.api('POST', '/api/anomalies/' + a.id + '/unarchive');
      if (r && r.detail) { this.uiErr(r.detail, '操作失败'); return; }
      this.uiAlert('已取回工作台', { type: 'success' });
      await this.loadArchived();
      await this.loadAnomalies();
    },

    openArchivedDetail(a) {
      const c = a.case || {};
      const lines = [
        '工单：' + (c.case_no || a.id),
        '异常类型：' + (a.anomaly_type_label || ''),
        '定责：' + (c.attribution_label || '未定责'),
        '问题环节：' + (a.located_node_label || '未定位'),
        '核查结论：' + (c.verify_conclusion || '—'),
        '结案报告：' + (c.close_summary || '—'),
        c.compensation_granted ? ('结算：' + a.compensation_amount + ' 元 · ' + (a.resolution || '')) : '结算：未结算',
        '归档时间：' + (a.archived_at || ''),
        a.archive_note ? ('归档说明：' + a.archive_note) : '',
      ].filter(Boolean);
      this.uiAlert(lines.join('\n'), { title: '卷宗详情 · ' + (c.case_no || a.id) });
    },

    async loadFeedback() {
      const r = await this.api('GET', '/api/feedback');
      this.feedbackList = Array.isArray(r) ? r : [];
    },

    fbPhotoPick(e) {
      const file = (e.target.files || [])[0];
      if (!file) return;
      const reader = new FileReader();
      reader.onload = async () => {
        const base64 = String(reader.result).split(',')[1] || '';
        this.feedbackForm.photoName = file.name;
        this.feedbackForm.photoPreview = reader.result;
        /* 复用照片上传接口，先落盘再提交反馈 */
        const up = await this.api('POST', '/api/photos/upload', {
          base64: base64, ext: (file.name.split('.').pop() || 'png'),
          order_id: null, node_type: 'feedback',
        });
        if (up && up.file_path) {
          this.feedbackForm.photos.push({ file_path: up.file_path, audit_status: up.audit_status || '' });
        }
      };
      reader.readAsDataURL(file);
    },

    async submitFeedback() {
      const title = (this.feedbackForm.title || '').trim();
      if (!title) { this.uiAlert('请填写问题标题', { type: 'warn' }); return; }
      const r = await this.api('POST', '/api/feedback', {
        title,
        description: this.feedbackForm.description || '',
        photos: this.feedbackForm.photos || [],
      });
      if (r && r.detail) { this.uiErr(r.detail, '提交失败'); return; }
      this.feedbackForm = { title: '', description: '', photos: [], photoName: '', photoPreview: '' };
      await this.loadFeedback();
      this.uiAlert('已提交，管理员会尽快处理。', { type: 'success', title: '反馈已提交' });
    },

    async handleFeedback(f, status) {
      let note = '';
      if (status === 'resolved') {
        note = await this.uiPrompt('处理说明（可留空）', {
          title: '标记为已解决',
          placeholder: '例如：已修复前端跳转，下版本上线',
          okText: '确认解决',
        });
        if (note === null) return;   // 用户取消
      }
      const r = await this.api('PATCH', '/api/feedback/' + f.id, { status, handle_note: note || '' });
      if (r && r.detail) { this.uiErr(r.detail, '操作失败'); return; }
      await this.loadFeedback();
      this.uiAlert('已更新为「' + (status === 'resolved' ? '已解决' : '处理中') + '」',
        { type: 'success' });
    },

    /* 带输入框的美化对话框（替代 window.prompt） */
    uiPrompt(message, opts) {
      const o = opts || {};
      return new Promise((resolve) => {
        this.uiDialog = {
          show: true, type: 'info', title: o.title || '请输入',
          subtitle: '', message: message,
          okText: o.okText || '确定', cancelText: o.cancelText || '取消',
          input: '', inputPlaceholder: o.placeholder || '',
          withInput: true,
        };
        this._uiResolve = (ok) => resolve(ok ? (this.uiDialog.input || '') : null);
      });
    },

    async loadAnomalies() {
      const list = await this.api('GET', '/api/anomalies');
      this.anomalies = Array.isArray(list) ? list : [];
      /* 保留用户已填的输入，只清掉已经不存在的工单 */
      const alive = {};
      (this.anomalies || []).forEach(a => { if (this.caseInputs[a.id]) alive[a.id] = this.caseInputs[a.id]; });
      this.caseInputs = alive;
      await this.enrichAnomalyCases();
    },

    async reportAnomaly() {
      if (this.anomalyType === 'other' && !(this.anomalyCustomType || '').trim()) {
        this.uiAlert('选择「其他」时请填写异常类型说明', { type: 'warn' });
        return;
      }
      if (!this.anomalyOrderId) { alert('请选择订单'); return; }
      await this.api('POST', '/api/anomalies', {
        order_id: this.anomalyOrderId,
        anomaly_type: this.anomalyType,
        reported_by: this.anomalyReporter || (this.me ? this.me.name : '用餐人'),
        description: this.anomalyType === 'lost' ? '外卖丢失' : '未配送到寝',
      });
      this.loadAnomalies();
    },

    async checkTimeouts() {
      const r = await this.api('POST', '/api/anomalies/check-timeouts');
      alert('触发补偿异常数：' + r.triggered.length);
      this.loadAnomalies();
    },

    async locateAnomaly(a) { await this.api('POST', `/api/anomalies/${a.id}/locate`); this.loadAnomalies(); },
    async handleAnomaly(a) { await this.api('POST', `/api/anomalies/${a.id}/handle`, { action: '核实中', operator: '站点负责人', detail: '正在核对交接与站点记录' }); this.loadAnomalies(); },

    async openContact(a, kind) {
      const contacts = await this.api('GET', `/api/anomalies/${a.id}/contacts`);
      if (contacts && contacts.detail) { this.uiErr(contacts.detail); return; }
      const map = { driver: 'driver', station: 'station', student: 'student', rider: 'driver' };
      const key = map[kind] || 'student';
      const target = contacts[key];
      const names = { driver: '运输车配送员', station: '楼下站点人员', student: '收货学生' };
      if (!target) {
        this.uiAlert('该订单暂无关联的' + names[key] + '（可能是未分配或楼栋未绑定站点）',
          { type: 'warn', title: '没有可联系的人' });
        return;
      }
      const drafts = {
        driver: '订单异常，请核实该环节运输情况',
        station: '订单异常，请核实楼下站点交接与上楼配送情况',
        student: '异常已处理，请查收',
      };
      this.contactModal = {
        show: true, anomaly: a, contacts, kind: key, target,
        detail: drafts[key] || '',
      };
    },

    closeContactModal() {
      this.contactModal = { show: false, anomaly: null, contacts: null, kind: '', target: null, detail: '' };
    },

    async confirmContact() {
      const m = this.contactModal;
      if (!m.anomaly) return;
      const action = m.kind === 'driver' ? '联系骑手'
        : (m.kind === 'station' ? '联系站点' : '反馈学生');
      const r = await this.api('POST', `/api/anomalies/${m.anomaly.id}/handle`, {
        action, operator: this.me ? this.me.name : '管理员', detail: m.detail,
      });
      if (r && r.detail) { alert(r.detail); return; }
      this.closeContactModal();
      this.loadAnomalies();
      await this.loadChatContacts();
      await this.loadChatThreads();
      alert(`已${action}，内容同时发送到与该${m.kind === 'rider' ? '骑手' : '学生'}的私聊会话`);
    },

    async compensateAnomaly(a) { await this.api('POST', `/api/anomalies/${a.id}/compensate`); this.loadAnomalies(); },
    async resolveAnomaly(a) { await this.api('POST', `/api/anomalies/${a.id}/resolve?resolution=已核实并退款完成`); this.loadAnomalies(); },

    async viewAnomalyTrajectory(a) {
      const no = (a.case && a.case.order_no) || a.order_no || '';
      if (!no) { this.uiErr('该工单没有关联订单号'); return; }
      this.current = 'tracking';
      this.trackOrderNo = no;
      this.trackSuggestOpen = false;
      if (!this.orders || !this.orders.length) {
        const all = await this.api('GET', '/api/orders');
        if (Array.isArray(all)) this.orders = all;
      }
      await this.loadTrajectory();
    },

    viewPhoto(node, photo) {
      this.photoView = { ...photo, node_label: node.node_label };
    },

    async planDispatch() {
      this.dispatch.plan = await this.api('POST', '/api/dispatch/plan');
      this.$nextTick(() => this.drawMap());
    },

    async refreshDispatchPlan() {
      const plan = await this.api('GET', '/api/dispatch/plan');
      if (plan && !plan.detail && plan.trips) {
        this.dispatch.plan = plan;
        this.$nextTick(() => this.drawMap());
      }
    },

    viewTripOrders(t) {
      this.dispatch.tripOrders = t;
    },

    currentStopName(t) {
      const stops = (t && t.stops) || [];
      if (!stops.length) return '—';
      const cur = stops.find(s => !s.all_delivered);
      return (cur || stops[0]).building;
    },

    selectTrip(i) {
      this.dispatch.selectedTrip = i;
      this.$nextTick(() => this.drawMap());
    },

    drawMapSoon() { if (this.dispatch.plan) this.$nextTick(() => this.drawMap()); },

    routeUpTo(route, stopName) {
      if (!stopName) return route;
      let cut = route.length;
      for (let i = route.length - 1; i >= 0; i--) {
        if (route[i].point === stopName) { cut = i + 1; break; }
      }
      return route.slice(0, cut);
    },

    drawMap() {
      if (!this.dispatch.plan) return;
      const el = document.getElementById('map');
      if (!el) return;
      if (typeof AMap === 'undefined') {
        el.innerHTML = '<div style="padding:40px;text-align:center;color:#64748b;">地图 SDK 未加载，请先在 index.html 填入高德 JS API Key 与安全密钥</div>';
        return;
      }
      if (this._amap && this._amap.getContainer && this._amap.getContainer() !== el) {
        this._amap.destroy();
        this._amap = null;
        this._riderMarkers = [];
      }
      if (!this._amap) this._amap = new AMap.Map('map', { zoom: 16 });
      const map = this._amap;
      map.clearMap();

      const colors = ['#e11d48', '#0ea5e9', '#f59e0b', '#10b981', '#8b5cf6', '#ec4899'];
      const trips = this.dispatch.plan.trips || [];
      if (!trips.length) return;

      // 单图模式：一次只画选中的一趟车，点上方车次标签切换查看
      let idx = this.dispatch.selectedTrip;
      if (typeof idx !== 'number' || idx < 0 || idx >= trips.length) idx = 0;
      this.dispatch.selectedTrip = idx;
      const t = trips[idx];
      const col = colors[idx % colors.length];

      // 渐进式路线：只画到「当前待送楼栋」，该楼栋送达后自动延伸到下一栋
      const stops = t.stops || [];
      const currentStop = stops.find(s => !s.all_delivered) || null;
      const visible = this.routeUpTo(t.route, currentStop ? currentStop.building : null);
      const path = visible.map(p => [p.lon, p.lat]);
      if (path.length > 1) {
        new AMap.Polyline({ path, strokeColor: col, strokeWeight: 5, strokeOpacity: 0.92, map });
      }

      const seen = new Set();
      visible.forEach(p => {
        if (!p.point || seen.has(p.point)) return;
        seen.add(p.point);
        new AMap.Marker({
          position: [p.lon, p.lat], map,
          content: '<div style="background:' + col + ';color:#fff;font-size:11px;padding:2px 6px;border-radius:3px;white-space:nowrap;">' + p.point + '</div>',
        });
      });

      this.drawRiders(map);
      if (visible && visible.length) {
        map.setFitView();
      } else {
        map.setCenter([103.8834, 30.7877]);
        map.setZoom(16);
      }
    },

    drawRiders(map) {
      if (this._riderMarkers) this._riderMarkers.forEach(m => m.remove());
      this._riderMarkers = [];
      const transitions = ['handover', 'in_campus', 'arrived_site', 'dorm_delivery'];
      this.orders.forEach(o => {
        if (!transitions.includes(o.status)) return;
        if (o.longitude == null || o.latitude == null) return;
        this._riderMarkers.push(new AMap.Marker({
          position: [o.longitude, o.latitude],
          map,
          content: '<div style="width:12px;height:12px;background:#f59e0b;border:2px solid #fff;border-radius:50%;box-shadow:0 0 4px rgba(0,0,0,.4);"></div>',
        }));
      });
    },

    async refreshRiders() {
      if (!this._amap) return;
      await this.loadOrders();
      this.drawRiders(this._amap);
    },

    async loadTransactions() {
      this.balance.transactions = await this.api('GET', '/api/balance/transactions?limit=50');
    },

    async adminRecharge() {
      const d = this.people.detail;
      if (!d) return;
      const amt = parseFloat(this.people.rechargeAmount);
      if (!amt || amt <= 0) { alert('请输入大于 0 的充值金额'); return; }
      const r = await this.api('POST', '/api/balance/recharge', {
        user_id: d.id, amount: amt, description: this.people.rechargeDesc || '',
      });
      if (r && r.detail) { alert(r.detail); return; }
      alert('充值成功');
      this.people.rechargeAmount = '';
      this.people.rechargeDesc = '';
      await this.openUserDetail(d);
      this.loadPeople();
    },

  }
}).mount('#app');
