// Ink scan: one tin label or ink card at a time. Server: vcl_procurement.ink_scan.
// Routes: /app/ink-scan, /app/ink-scan/<tin ID>, /app/ink-scan/ink/<colour>, /app/ink-scan/mr/<request>,
// /app/ink-scan/cards. Built for a phone at 390px; the same page works on a desktop.
frappe.pages['ink-scan'].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __('Ink scan'), single_column: true });
	wrapper.ink_scan = new InkScan(page);
};
frappe.pages['ink-scan'].on_page_show = function (wrapper) {
	if (wrapper.ink_scan) wrapper.ink_scan.route();
};

const ISM = 'vcl_procurement.ink_scan.';
const ise = (v) => frappe.utils.escape_html(v == null ? '' : String(v));
const isn = (v) => (v == null || v === '' ? '' : Number(v).toLocaleString(undefined, { maximumFractionDigits: 2 }));
const isd = (v) => (v ? frappe.datetime.str_to_user(String(v).slice(0, 10)) : '');
const isdt = (v) => (v ? frappe.datetime.str_to_user(String(v).slice(0, 16)) : '');
const isuuid = () => (crypto.randomUUID ? crypto.randomUUID()
	: 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
		const r = (Math.random() * 16) | 0; return (c === 'x' ? r : (r & 0x3) | 0x8).toString(16);
	}));
const TIN_RE = /VCL-IC-\d{4}-\d{4,6}/i;

class InkScan {
	constructor(page) {
		this.page = page;
		this.$root = $(page.main).addClass('iks');
		$(`<style>${IKS_CSS}</style>`).appendTo(this.$root.parent());
		this.page.set_secondary_action(__('Scan'), () => this.scan((code) => this.open(code)));
		this.home = null;
	}

	call(method, args, post) {
		return frappe.call({ method: ISM + method, args, type: post ? 'POST' : 'GET', freeze: !!post })
			.then((r) => r.message);
	}

	async ensureHome() {
		if (!this.home) this.home = await this.call('home');
		return this.home;
	}

	async route() {
		const r = frappe.get_route().slice(1);
		try {
			await this.ensureHome();
			if (!r.length) return this.showHome();
			if (r[0] === 'ink' && r[1]) return this.showInk(decodeURIComponent(r[1]));
			if (r[0] === 'mr' && r[1]) return this.showPo(decodeURIComponent(r.slice(1).join('/')));
			if (r[0] === 'cards') return this.showCards();
			return this.showTin(decodeURIComponent(r.join('/')));
		} catch (e) {
			this.$root.html(`<div class="iks-msg bad">${__('Could not open this.')}<p>${ise(e.message || '')}</p></div>
				<button class="btn btn-default iks-wide" data-home>${__('Back to scan')}</button>`);
			this.bindCommon();
		}
	}

	open(code) {
		const text = String(code || '').trim();
		const tin = TIN_RE.exec(text);
		if (tin) return frappe.set_route('ink-scan', tin[0].toUpperCase());
		const ink = /\/ink-scan\/ink\/([^/?#]+)/.exec(text);
		if (ink) return frappe.set_route('ink-scan', 'ink', decodeURIComponent(ink[1]));
		frappe.show_alert({ message: __('That is not a tin label or an ink card.'), indicator: 'orange' });
	}

	// ------------------------------------------------------------ camera

	scan(done) {
		if (frappe.ui.Scanner) {
			const s = new frappe.ui.Scanner({
				dialog: true, multiple: false,
				on_scan: (r) => {
					const text = typeof r === 'string' ? r : (r && (r.decodedText || r.text || (r.result && r.result.text)));
					if (s.dialog) s.dialog.hide();
					if (text) done(text);
				},
			});
			return;
		}
		frappe.prompt({ fieldname: 'code', fieldtype: 'Data', label: __('Tin ID or code') }, (v) => done(v.code), __('Scan'));
	}

	bindCommon() {
		this.$root.find('[data-home]').on('click', () => frappe.set_route('ink-scan'));
		this.$root.find('[data-ink]').on('click', (e) => frappe.set_route('ink-scan', 'ink', $(e.currentTarget).data('ink')));
		this.$root.find('[data-tin]').on('click', (e) => frappe.set_route('ink-scan', $(e.currentTarget).data('tin')));
	}

	// ------------------------------------------------------------ home

	showHome() {
		const h = this.home;
		this.page.set_title(__('Ink scan'));
		this.$root.html(`
			<button class="btn btn-primary iks-big" data-scan>${__('Scan a tin or ink card')}</button>
			<form class="iks-box" data-code autocomplete="off">
				<input class="form-control" name="code" placeholder="${__('Or type VCL-IC-…')}" aria-label="${__('Tin ID')}">
				<button class="btn btn-default">${__('Open')}</button></form>
			<h5 class="iks-h">${__('No tin to scan?')}</h5>
			<input class="form-control" data-find placeholder="${__('Find an ink, e.g. cyan')}" aria-label="${__('Find an ink')}">
			<div class="iks-list" data-found></div>
			${h.access.buy ? `<h5 class="iks-h">${__('Raise a PO from a request')}</h5>
			<form class="iks-box" data-mr autocomplete="off"><input class="form-control" name="mr" placeholder="MAT-MR-2026-…">
				<button class="btn btn-default">${__('Open')}</button></form>` : ''}
			<button class="btn btn-default iks-wide" data-cards>${__('Print ink cards')}</button>
			<p class="iks-note">${__('Each tin label opens that one tin. When an ink has run out, scan its ink card or find it by name.')}
			${h.posting ? '' : `<br>${__('Issues and moves are saved as drafts for now; a Stock Manager submits them.')}`}</p>`);
		this.$root.find('[data-scan]').on('click', () => this.scan((c) => this.open(c)));
		this.$root.find('[data-code]').on('submit', (e) => { e.preventDefault(); this.open(e.currentTarget.code.value); });
		this.$root.find('[data-mr]').on('submit', (e) => {
			e.preventDefault(); const v = e.currentTarget.mr.value.trim(); if (v) frappe.set_route('ink-scan', 'mr', v);
		});
		this.$root.find('[data-cards]').on('click', () => frappe.set_route('ink-scan', 'cards'));
		const $f = this.$root.find('[data-found]');
		this.$root.find('[data-find]').on('input', (e) => {
			const words = e.currentTarget.value.toLowerCase().split(/\s+/).filter(Boolean);
			const hits = words.length ? h.colours.filter((c) => words.every((w) => c.colour.toLowerCase().includes(w))) : [];
			$f.html(words.length && !hits.length ? `<p class="iks-note">${__('No ink matches. Try a shorter word.')}</p>`
				: hits.slice(0, 12).map((c) => `<button class="iks-row" data-ink="${ise(c.key)}"><b>${ise(c.colour)}</b>
					<span class="iks-chip ${c.state}">${isn(c.qty)} ${ise(c.uom)} · ${c.tins} ${c.tins === 1 ? __('tin') : __('tins')}</span></button>`).join(''));
			this.bindCommon();
		});
	}

	// ------------------------------------------------------------ colour balance

	balance(c, extra) {
		const max = Math.max(c.level * 2, c.qty, 1);
		return `<div class="iks-muted">${ise(c.colour)} ${__('in')} ${ise(this.home.warehouse)}, ${__('all brands')}</div>
			<div class="iks-bal"><span class="iks-count">${isn(c.qty)} ${ise(c.uom)}</span>
				<span class="iks-muted">${c.tins} ${c.tins === 1 ? __('labelled tin') : __('labelled tins')}</span></div>
			<div class="iks-bar"><i class="${c.state}" style="width:${Math.min(100, (c.qty / max) * 100)}%"></i>
				${c.level ? `<span class="iks-mark" style="left:${(c.level / max) * 100}%"></span>` : ''}</div>
			<div class="iks-small">${c.level ? __('Reorder level {0} {1}', [isn(c.level), ise(c.uom)]) : __('No reorder level set')}${extra || ''}</div>
			<ul class="iks-brands">${c.brands.map((b) => `<li><b>${ise(b.brand)}</b><span class="iks-muted">${ise(b.item_code)}${b.pack ? ' · ' + isn(b.pack) + ' ' + ise(c.uom) + ' ' + __('tins') : ''}</span>
				<span>${b.tins ? b.tins + ' ' + (b.tins === 1 ? __('tin') : __('tins')) + ' · ' : ''}${isn(b.qty)} ${ise(c.uom)}</span></li>`).join('')}</ul>`;
	}

	// ------------------------------------------------------------ one tin

	async showTin(code, message) {
		const d = await this.call('tin_page', { code });
		this.tin = d;
		const t = d.tin, s = d.state, a = d.actions;
		this.page.set_title(t.id);
		const ev = s.event || {};
		const warn = s.state === 'issued'
			? `<div class="iks-msg warn">${__("Already issued. Don't issue this tin again.")}
				<p>${__('Issued {0} to {1}, collected by {2}.', [isdt(ev.event_at), ise(ev.job_card || ev.work_order || ev.reason), ise(ev.collected_by)])}</p></div>`
			: s.state === 'empty' ? `<div class="iks-msg bad">${__('This tin was marked empty on {0}.', [isd(ev.event_at)])}
				${ev.life_days != null ? `<p>${__('It lasted {0} days.', [ev.life_days])}</p>` : ''}</div>`
			: s.state === 'not_arrived' ? `<div class="iks-msg warn">${__('This tin has not been received yet.')}
				<p><a href="/receive?c=${encodeURIComponent(t.id)}">${__('Open receiving')}</a></p></div>` : '';
		this.$root.html(`
			${message ? `<div class="iks-msg ok">${ise(message)}</div>` : ''}${warn}
			<section class="iks-card focus">
				<div class="iks-muted">${ise(t.brand || '')}${t.qty ? (t.brand ? ' · ' : '') + isn(t.qty) + ' ' + ise(t.stock_uom) + ' ' + __('tin') : ''}</div>
				<div class="iks-title">${ise(t.item_name || t.item_code)}</div>
				<div class="iks-id">${ise(t.id)}</div><span class="iks-chip ${s.chip}">${ise(s.label)}</span>
				<dl>${t.received_on ? `<dt>${__('Received')}</dt><dd>${isd(t.received_on)}${t.purchase_order ? ' · ' + ise(t.purchase_order) : ''}</dd>` : ''}
				${t.supplier_lot ? `<dt>${__('Lot')}</dt><dd>${ise(t.supplier_lot)}${t.expiry_date ? ' · ' + __('expires {0}', [isd(t.expiry_date)]) : ''}</dd>` : ''}
				${s.state !== 'in_room' && s.state !== 'issued' && s.state !== 'empty' ? `<dt>${__('Where')}</dt><dd>${ise(t.warehouse || '')}</dd>` : ''}</dl>
			</section>
			${d.colour ? `<section class="iks-card">${this.balance(d.colour)}</section>` : ''}
			<section class="iks-card" data-actions>
				${a.issue ? `<button class="btn btn-primary iks-big" data-act="issue">${__('Issue to a job')}</button>` : ''}
				${s.state === 'in_room' && !a.issue ? `<p class="iks-lock">${__('Only Peter (Ink Issuer role) can issue ink.')}</p>` : ''}
				${a.empty ? `<button class="btn btn-primary iks-big" data-act="empty">${__('Mark empty')}</button>
					<p class="iks-small">${__('Mark it empty when the tin is finished, so we learn how long tins last.')}</p>` : ''}
				<div class="iks-two">
					${a.reorder && d.colour ? `<button class="btn btn-default" data-ink="${ise(d.colour.key)}">${__('Reorder')}</button>` : ''}
					${a.move ? `<button class="btn btn-default" data-act="move">${__('Move')}</button>` : ''}
				</div>
				<button class="btn btn-link iks-wide" data-home>${__('Scan the next tin')}</button>
			</section>`);
		this.bindCommon();
		this.$root.find('[data-act=issue]').on('click', () => this.issueForm());
		this.$root.find('[data-act=empty]').on('click', () => this.emptyForm());
		this.$root.find('[data-act=move]').on('click', () => this.moveForm());
		window.scrollTo(0, 0);
	}

	afterAction(d) {
		this.tin = d;
		const c = d.colour;
		let extra = '';
		if (d.stock_entry && !d.stock_entry.submitted) {
			extra += `<p>${__('Saved as draft {0}; a Stock Manager submits it.', [ise(d.stock_entry.name)])}</p>`;
		}
		const low = c && (c.state === 'low' || c.state === 'out');
		this.$root.html(`<div class="iks-msg ok">${ise(d.message)}${extra}</div>
			${c ? `<section class="iks-card">${this.balance(c)}</section>` : ''}
			${low ? `<div class="iks-msg warn">${c.state === 'out' ? __('{0} has run out.', [ise(c.colour)]) : __('{0} is now below its reorder level.', [ise(c.colour)])}</div>` : ''}
			<section class="iks-card">
				${low ? `<button class="btn btn-primary iks-big" data-ink="${ise(c.key)}">${__('Reorder')}</button>` : ''}
				<button class="btn btn-default iks-wide" data-home>${__('Scan the next tin')}</button>
				<button class="btn btn-link iks-wide" data-tin="${ise(d.tin.id)}">${__('Back to this tin')}</button></section>`);
		this.bindCommon();
		window.scrollTo(0, 0);
	}

	issueForm() {
		const t = this.tin.tin, h = this.home;
		const purposes = [['job_card', __('Job card')], ['general', __('General use')]];
		if (h.work_orders) purposes.push(['work_order', __('Work order')]);
		const rid = isuuid();
		this.$root.find('[data-actions]').replaceWith(`<form class="iks-card" data-issue autocomplete="off">
			<h4>${__('Issue this tin')}</h4>
			<div class="iks-seg">${purposes.map(([k, l], i) => `<button type="button" data-purpose="${k}" aria-pressed="${i === 0}">${l}</button>`).join('')}</div>
			<label data-for="job_card"><b>${__('Job card')}</b> ${__('Required. Scan the job card or type its number.')}
				<div class="iks-box"><input class="form-control" name="job_card" autocapitalize="characters"><button type="button" class="btn btn-default" data-jc>${__('Scan')}</button></div></label>
			<label data-for="general" hidden><b>${__('What for')}</b>
				<select class="form-control" name="reason"><option value="">${__('Pick a reason')}</option>${h.reasons.map((r) => `<option>${ise(r)}</option>`).join('')}</select></label>
			<label data-for="work_order" hidden><b>${__('Work order')}</b><input class="form-control" name="work_order"></label>
			<label><b>${__('Collected by')}</b><input class="form-control" name="collected_by" list="iks-collectors">
				<datalist id="iks-collectors">${h.collectors.map((c) => `<option value="${ise(c)}">`).join('')}</datalist></label>
			<label><b>${__('Quantity')}</b> ${t.qty ? __('The whole tin unless you change it.') : __('This tin has no known quantity: enter it.')}
				<div class="iks-box"><input class="form-control" name="qty" inputmode="decimal" value="${t.qty ? isn(t.qty) : ''}"><span class="iks-unit">${ise(t.stock_uom)}</span></div></label>
			<label><b>${__('Note')}</b> ${__('Optional.')}<input class="form-control" name="note"></label>
			<p class="iks-small">${__('Takes the ink out of {0} and marks the tin issued.', [ise(h.warehouse)])}</p>
			<button class="btn btn-primary iks-big" type="submit">${__('Issue')}</button>
			<button class="btn btn-link iks-wide" type="button" data-cancel>${__('Cancel')}</button></form>`);
		const $f = this.$root.find('[data-issue]');
		let purpose = 'job_card';
		$f.find('[data-purpose]').on('click', (e) => {
			purpose = $(e.currentTarget).data('purpose');
			$f.find('[data-purpose]').attr('aria-pressed', false); $(e.currentTarget).attr('aria-pressed', true);
			$f.find('[data-for]').each((_, el) => { el.hidden = $(el).data('for') !== purpose; });
		});
		$f.find('[data-jc]').on('click', () => this.scan((code) => { $f.find('[name=job_card]').val(String(code).split('/').pop().toUpperCase()); }));
		$f.find('[data-cancel]').on('click', () => this.showTin(t.id));
		$f.on('submit', async (e) => {
			e.preventDefault();
			const f = e.currentTarget;
			const form = { purpose, job_card: f.job_card.value, reason: f.reason.value, work_order: f.work_order.value,
				collected_by: f.collected_by.value, qty: f.qty.value.replace(/,/g, ''), note: f.note.value };
			this.afterAction(await this.call('issue', { request_id: rid, code: t.id, form: JSON.stringify(form) }, true));
		});
		$f.find('[name=job_card]').trigger('focus');
	}

	emptyForm() {
		const t = this.tin.tin, rid = isuuid();
		this.$root.find('[data-actions]').replaceWith(`<form class="iks-card" data-empty>
			<h4>${__('Mark this tin empty')}</h4>
			<p class="iks-small">${__('Records the day the tin ran out. No stock moves: it was already issued.')}</p>
			<label><b>${__('Note')}</b> ${__('Optional.')}<input class="form-control" name="note"></label>
			<button class="btn btn-primary iks-big" type="submit">${__('Mark empty')}</button>
			<button class="btn btn-link iks-wide" type="button" data-cancel>${__('Not empty yet')}</button></form>`);
		const $f = this.$root.find('[data-empty]');
		$f.find('[data-cancel]').on('click', () => this.showTin(t.id));
		$f.on('submit', async (e) => {
			e.preventDefault();
			this.afterAction(await this.call('mark_empty', { request_id: rid, code: t.id, note: e.currentTarget.note.value }, true));
		});
	}

	moveForm() {
		const t = this.tin.tin, rid = isuuid();
		this.$root.find('[data-actions]').replaceWith(`<form class="iks-card" data-move autocomplete="off">
			<h4>${__('Move this tin out of the Ink Room')}</h4>
			<p class="iks-small">${__('Rare. Use Issue for ink going to a job.')}</p>
			<label><b>${__('To')}</b><select class="form-control" name="to"><option value="">${__('Pick a warehouse')}</option>
				${this.home.warehouses.map((w) => `<option>${ise(w)}</option>`).join('')}</select></label>
			<label><b>${__('Why')}</b><input class="form-control" name="reason" placeholder="${__('e.g. lid damaged, returning to supplier')}"></label>
			<label><b>${__('Quantity')}</b><div class="iks-box"><input class="form-control" name="qty" inputmode="decimal" value="${t.qty ? isn(t.qty) : ''}"><span class="iks-unit">${ise(t.stock_uom)}</span></div></label>
			<button class="btn btn-primary iks-big" type="submit">${__('Move')}</button>
			<button class="btn btn-link iks-wide" type="button" data-cancel>${__('Cancel')}</button></form>`);
		const $f = this.$root.find('[data-move]');
		$f.find('[data-cancel]').on('click', () => this.showTin(t.id));
		$f.on('submit', async (e) => {
			e.preventDefault();
			const f = e.currentTarget;
			const form = { to: f.to.value, reason: f.reason.value, qty: f.qty.value.replace(/,/g, '') };
			this.afterAction(await this.call('move', { request_id: rid, code: t.id, form: JSON.stringify(form) }, true));
		});
	}

	// ------------------------------------------------------------ one colour and Reorder

	async showInk(key) {
		const d = await this.call('ink_page', { key });
		this.ink = d;
		const c = d.colour, l = d.last_issue;
		this.page.set_title(c.colour);
		this.$root.html(`
			<section class="iks-card focus"><div class="iks-title">${ise(c.colour)}</div>
				${c.state === 'out' ? `<span class="iks-chip out">${__('Run out')}</span>` : c.state === 'low' ? `<span class="iks-chip low">${__('Below reorder level')}</span>` : ''}</section>
			<section class="iks-card">${this.balance(c, l ? ' · ' + __('last tin issued {0}', [isd(l.event_at)]) : '')}</section>
			<section class="iks-card"><dl>
				<dt>${__('On order')}</dt><dd>${d.open.length ? d.open.map((o) => `${ise(o.name)}${o.draft ? ' (' + __('draft') + ')' : ''} · ${isn(o.qty)}`).join('<br>') : __('Nothing')}</dd>
				${d.life ? `<dt>${__('A tin lasts')}</dt><dd>${__('about {0} days', [d.life.days])} <span class="iks-muted">(${__('last {0} tins', [d.life.tins])})</span></dd>` : ''}
			</dl></section>
			<section class="iks-card" data-actions>
				${d.access.reorder ? `<button class="btn btn-primary iks-big" data-act="reorder">${__('Reorder')}</button>` : ''}
				<button class="btn btn-link iks-wide" data-home>${__('Back to scan')}</button></section>`);
		this.bindCommon();
		this.$root.find('[data-act=reorder]').on('click', () => this.reorderForm());
		window.scrollTo(0, 0);
	}

	reorderForm(force) {
		const d = this.ink, c = d.colour;
		const brands = c.brands.filter((b) => b.brand !== '-');
		this.$root.find('[data-actions]').replaceWith(`<form class="iks-card" data-reorder autocomplete="off">
			<h4>${__('Reorder {0}', [ise(c.colour)])}</h4>
			${d.open.length ? `<div class="iks-msg warn">${__('Already on order:')}<p>${d.open.map((o) => `${ise(o.kind)} ${ise(o.name)} · ${isn(o.qty)} ${ise(c.uom)} · ${isd(o.on)}${o.supplier ? ' · ' + ise(o.supplier) : ''}`).join('<br>')}</p></div>` : ''}
			<label><b>${__('Quantity')}</b> ${d.default_qty ? __('Pre-filled from the usual order.') : ''}
				<div class="iks-box"><input class="form-control" name="qty" inputmode="decimal" value="${d.default_qty ? isn(d.default_qty) : ''}"><span class="iks-unit">${ise(c.uom)}</span></div></label>
			<label><b>${__('Brand')}</b> ${__('Leave on Any brand unless a job needs a specific one.')}
				<select class="form-control" name="brand"><option>${ise(d.brands_any)}</option>${brands.map((b) => `<option>${ise(b.brand)}</option>`).join('')}</select></label>
			<label><b>${__('Note for purchasing')}</b> ${__('Optional.')}<input class="form-control" name="note"></label>
			<label><b>${__('Needed by')}</b><input class="form-control" type="date" name="needed_by"></label>
			<p class="iks-small">${__('Raises a Material Request for {0}. Purchasing picks the supplier when they raise the PO.', [ise(this.home.warehouse)])}</p>
			<button class="btn btn-primary iks-big" type="submit">${d.open.length ? __('Raise another request anyway') : __('Raise request')}</button>
			<button class="btn btn-link iks-wide" type="button" data-cancel>${d.open.length ? __('Leave it, the open order covers it') : __('Cancel')}</button></form>`);
		const $f = this.$root.find('[data-reorder]');
		$f.find('[data-cancel]').on('click', () => this.showInk(c.key));
		$f.on('submit', async (e) => {
			e.preventDefault();
			const f = e.currentTarget;
			const form = { qty: f.qty.value.replace(/,/g, ''), brand: f.brand.value, note: f.note.value, needed_by: f.needed_by.value };
			const r = await this.call('reorder', { key: c.key, form: JSON.stringify(form), force: d.open.length ? 1 : 0 }, true);
			if (!r.raised) { d.open = r.open; return this.reorderForm(); }
			this.$root.html(`<div class="iks-msg ok">${__('Material Request {0} raised', [ise(r.raised.name)])}
				<p>${isn(r.raised.qty)} ${ise(c.uom)} ${__('of')} ${ise(c.colour)} · ${ise(r.raised.brand)}${r.raised.note ? ' · ' + ise(r.raised.note) : ''}</p></div>
				<section class="iks-card"><button class="btn btn-primary iks-big" data-home>${__('Scan the next tin')}</button>
				${r.access.buy ? `<button class="btn btn-default iks-wide" data-po="${ise(r.raised.name)}">${__('Raise the PO now')}</button>` : ''}</section>`);
			this.bindCommon();
			this.$root.find('[data-po]').on('click', (ev) => frappe.set_route('ink-scan', 'mr', $(ev.currentTarget).data('po')));
		});
	}

	// ------------------------------------------------------------ PO step

	async showPo(mr) {
		const d = await this.call('po_page', { mr });
		this.page.set_title(d.mr);
		if (!d.lines.length) {
			this.$root.html(`<div class="iks-msg warn">${__('{0} has no ink lines.', [ise(d.mr)])}</div><button class="btn btn-default iks-wide" data-home>${__('Back to scan')}</button>`);
			return this.bindCommon();
		}
		const cur = (o) => (o.rate ? `${isn(o.rate)} / ${ise(d.lines[0].uom)} · ${isd(o.last_date)}` : __('Never bought'));
		this.$root.html(`
			<section class="iks-card focus"><div class="iks-muted">${ise(d.mr)} · ${ise(d.status)} · ${isd(d.transaction_date)}</div></section>
			${d.lines.map((l) => {
				const pick = (l.options.find((o) => !o.off_brand && o.last_bought) || l.options.find((o) => !o.off_brand) || l.options[0]).item_code;
				return `<section class="iks-card" data-line="${ise(l.row)}">
				<div class="iks-title">${ise(l.colour)} · ${isn(l.qty)} ${ise(l.uom)}</div>
				<dl><dt>${__('Brand')}</dt><dd>${ise(l.wanted)}</dd><dt>${__('In stock')}</dt><dd>${isn(l.stock)} ${ise(l.uom)} ${__('all brands')}</dd>
				${l.description ? `<dt>${__('Note')}</dt><dd>${ise(l.description)}</dd>` : ''}</dl>
				${l.options.map((o) => `<label class="iks-sup${o.off_brand ? ' off' : ''}"><input type="radio" name="p-${ise(l.row)}" value="${ise(o.item_code)}" ${o.item_code === pick ? 'checked' : ''}>
					<span><b>${ise(o.brand)}</b> ${o.last_bought ? `<span class="iks-chip blue">${__('Last bought')}</span>` : ''}${o.cheapest ? `<span class="iks-chip ok">${__('Cheapest')}</span>` : ''}${o.off_brand ? `<span class="iks-chip low">${__('Not the brand asked for')}</span>` : ''}
					<span class="iks-grid"><span>${__('Supplier')}</span><b>${ise(o.supplier || '-')}</b><span>${__('Our stock')}</span><b>${isn(o.stock)}</b>
					<span>${__('Last price')}</span><b>${cur(o)}</b><span>${__('Lead time')}</span><b>${o.lead_days ? __('{0} days', [o.lead_days]) : '-'}</b></span></span></label>`).join('')}
			</section>`; }).join('')}
			<section class="iks-card"><button class="btn btn-primary iks-big" data-make>${__('Create draft PO')}</button>
				<p class="iks-small">${__('Opens the draft for you to check and submit in ERPNext.')}</p></section>`);
		this.$root.find('[data-make]').on('click', async () => {
			const picks = {};
			this.$root.find('[data-line]').each((_, el) => { picks[$(el).data('line')] = $(el).find('input:checked').val(); });
			const r = await this.call('make_po', { mr: d.mr, picks: JSON.stringify(picks) }, true);
			frappe.set_route('Form', 'Purchase Order', r.name);
		});
	}

	// ------------------------------------------------------------ ink cards

	async showCards() {
		this.page.set_title(__('Ink cards'));
		const r = await this.call('cards');
		this.$root.html(`<p class="iks-small">${__('One laminated card per ink, kept where that ink sits. No balance is printed: scanning opens the live stock and Reorder. Print at 100% on A4; cards are 90 × 55 mm.')}</p>
			<div class="iks-two"><button class="btn btn-primary" data-print>${__('Print {0} cards', [r.count])}</button>
			<button class="btn btn-default" data-home>${__('Back to scan')}</button></div>
			<iframe class="iks-cards" title="${__('Ink cards')}"></iframe>`);
		const frame = this.$root.find('iframe')[0];
		frame.srcdoc = r.html;
		this.$root.find('[data-print]').on('click', () => frame.contentWindow.print());
		this.bindCommon();
	}
}

const IKS_CSS = `
.iks{max-width:560px;margin:0 auto;padding-bottom:72px}
.iks .btn{min-height:44px}
.iks-big{width:100%;font-size:17px;font-weight:700;padding:12px;margin-top:10px}
.iks-wide{width:100%;margin-top:10px}
.iks-two{display:flex;gap:8px;margin-top:10px}.iks-two>*{flex:1}
.iks-box{display:flex;gap:8px;margin-top:10px}.iks-box input{flex:1;font-size:16px;min-height:44px}
.iks .form-control{font-size:16px;min-height:44px}
.iks-unit{align-self:center;color:var(--text-muted)}
.iks-h{margin:22px 2px 6px;color:var(--text-muted);text-transform:uppercase;font-size:12px;letter-spacing:.4px}
.iks-card{background:var(--card-bg);border:1px solid var(--border-color);border-radius:12px;margin-top:14px;padding:16px}
.iks-card.focus{border:2px solid var(--primary)}
.iks-card h4{margin:0 0 4px;font-size:17px}
.iks-title{font-size:21px;font-weight:800;line-height:1.2;margin:2px 0}
.iks-id{font-weight:700}
.iks-muted{color:var(--text-muted);font-size:14px}
.iks-small{color:var(--text-muted);font-size:13px;margin:8px 0 0}
.iks-note{color:var(--text-muted);font-size:13px;margin-top:16px;text-align:center}
.iks-lock{color:var(--text-muted);font-size:13px;margin:8px 0 0}
.iks-count{font-size:28px;font-weight:800;color:var(--primary)}
.iks-bal{display:flex;align-items:baseline;gap:8px;flex-wrap:wrap}
.iks-bar{height:10px;background:var(--control-bg);border-radius:999px;overflow:hidden;margin-top:8px;position:relative}
.iks-bar i{display:block;height:100%;background:var(--green-500,#2E7D32)}
.iks-bar i.low{background:var(--orange-500,#C77700)}.iks-bar i.out{background:var(--red-500,#B3261E)}
.iks-mark{position:absolute;top:-2px;bottom:-2px;width:2px;background:var(--text-color)}
.iks-brands{list-style:none;margin:12px 0 0;padding:0}
.iks-brands li{display:grid;grid-template-columns:5em minmax(0,1fr) auto;gap:8px;padding:8px 0;border-top:1px solid var(--border-color);font-size:15px}
.iks dl{display:grid;grid-template-columns:auto minmax(0,1fr);gap:6px 12px;margin:10px 0 0}
.iks dt{color:var(--text-muted);font-weight:400}.iks dd{margin:0;font-weight:600}
.iks-chip{display:inline-block;font-size:12px;font-weight:700;border-radius:999px;padding:3px 10px;margin:6px 4px 0 0;background:var(--control-bg)}
.iks-chip.ok{background:var(--green-100,#E4F4E6);color:var(--green-700,#2E7D32)}
.iks-chip.warn,.iks-chip.low{background:var(--orange-100,#FFF1D6);color:var(--orange-700,#8A5C00)}
.iks-chip.bad,.iks-chip.out{background:var(--red-100,#FDE7E4);color:var(--red-700,#B3261E)}
.iks-chip.blue{background:var(--blue-100,#E6E9FA);color:var(--blue-700,#2B3990)}
.iks-msg{margin-top:14px;padding:12px 14px;border-radius:10px;font-weight:600}
.iks-msg p{margin:6px 0 0;font-weight:400;font-size:14px;color:var(--text-color)}
.iks-msg.ok{background:var(--green-100,#E4F4E6);color:var(--green-700,#2E7D32)}
.iks-msg.warn{background:var(--orange-100,#FFF1D6);color:var(--orange-700,#8A5C00)}
.iks-msg.bad{background:var(--red-100,#FDE7E4);color:var(--red-700,#B3261E)}
.iks label{display:flex;flex-direction:column;gap:4px;font-size:13px;color:var(--text-muted);margin-top:12px;font-weight:400}
.iks label b{color:var(--text-color);font-size:14px}
.iks label[hidden]{display:none}
.iks-seg{display:flex;background:var(--control-bg);border-radius:10px;padding:3px;gap:3px;margin-top:10px}
.iks-seg button{flex:1;min-height:40px;border:0;background:transparent;border-radius:8px;font-weight:600;color:var(--text-muted)}
.iks-seg button[aria-pressed=true]{background:var(--card-bg);color:var(--primary);box-shadow:0 1px 2px rgba(0,0,0,.1)}
.iks-list{display:grid;gap:8px;margin-top:10px}
.iks-row{display:flex;justify-content:space-between;align-items:center;gap:8px;text-align:left;background:var(--card-bg);border:1px solid var(--border-color);border-radius:10px;padding:10px 12px;min-height:48px}
.iks-sup{flex-direction:row!important;gap:12px!important;border:1px solid var(--border-color);border-radius:12px;padding:12px;color:var(--text-color)!important;font-size:15px!important}
.iks-sup input{width:20px;height:20px;flex:none;margin-top:2px}
.iks-sup.off{opacity:.75}
.iks-grid{display:grid;grid-template-columns:auto minmax(0,1fr);gap:4px 12px;margin-top:8px;font-size:14px}
.iks-grid span{color:var(--text-muted)}
.iks-cards{width:100%;height:70vh;border:1px solid var(--border-color);border-radius:8px;margin-top:14px;background:#fff}
`;
