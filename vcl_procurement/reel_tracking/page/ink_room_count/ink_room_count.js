// Ink Room count: Register, Tick and Book for the tins in the Ink Room.
// Server: vcl_procurement.ink_count (which calls the existing tagged_stock / existing_stock
// functions). This page posts no stock; Book prepares drafts that Tanuj submits in ERPNext.
frappe.pages['ink-room-count'].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __('Ink Room count'), single_column: true });
	new InkRoomCount(page);
};

const IRC = 'vcl_procurement.ink_count.';
const ES = 'vcl_procurement.existing_stock.';
const esc = (v) => frappe.utils.escape_html(v == null ? '' : String(v));
const num = (v) => (v == null || v === '' ? '' : Number(v).toLocaleString(undefined, { maximumFractionDigits: 3 }));
const uuid = () => (crypto.randomUUID ? crypto.randomUUID()
	: 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
		const r = (Math.random() * 16) | 0; return (c === 'x' ? r : (r & 0x3) | 0x8).toString(16);
	}));
const OUTCOMES = [['Present', __('Present')], ['Not found', __('Not found')], ['Held', __('Held')]];

class InkRoomCount {
	constructor(page) {
		this.page = page;
		this.$root = $(page.main).addClass('irc');
		this.tab = 'register';
		this.opened = [];
		this.ticks = {}; // sheet -> {tag: {outcome, note}}
		this.page.set_secondary_action(__('Reload'), () => this.load());
		this.load();
	}

	call(method, args, post) {
		return frappe.call({ method, args, type: post ? 'POST' : 'GET', freeze: !!post }).then((r) => r.message);
	}

	async load() {
		this.data = await this.call(IRC + 'count_page');
		if (this.data.access.book) this.book = await this.call(IRC + 'book_page');
		this.render();
	}

	render() {
		const d = this.data;
		const tabs = [['register', __('1. Register')], ['tick', __('2. Tick')]];
		if (d.access.book) tabs.push(['book', __('3. Book')]);
		this.$root.html(`
			<style>${IRC_CSS}</style>
			<p class="irc-where">${esc(d.warehouse)} · ${esc(d.company)}</p>
			<div class="irc-tabs">${tabs.map(([k, l]) => `<button class="btn ${k === this.tab ? 'btn-primary' : 'btn-default'}" data-tab="${k}">${l}</button>`).join('')}</div>
			<div class="irc-body"></div>
			<p class="irc-notice text-muted">${esc(d.notice)}</p>`);
		this.$root.find('[data-tab]').on('click', (e) => { this.tab = $(e.currentTarget).data('tab'); this.render(); });
		const $b = this.$root.find('.irc-body');
		if (this.tab === 'register') this.renderRegister($b);
		else if (this.tab === 'tick') this.renderTick($b);
		else this.renderBook($b);
	}

	// ------------------------------------------------------------ 1. Register

	renderRegister($b) {
		const d = this.data;
		$b.html(`
			<div class="irc-card">
				<label>${__('Ink (colour and brand)')}</label>
				<input class="form-control" list="irc-items" data-f="item" placeholder="${__('Type to search, e.g. Process Cyan')}">
				<div class="irc-stock" data-f="stock"></div>
				<datalist id="irc-items">${d.items.map((i) => `<option value="${esc(i.item_name)} · ${esc(i.name)}"></option>`).join('')}</datalist>
				<div class="irc-row">
					<div><label>${__('Pack size per tin')} <span data-f="uom"></span></label><input class="form-control" type="number" inputmode="decimal" min="0" step="any" data-f="nominal_qty"></div>
					<div><label>${__('Full tins')}</label><input class="form-control" type="number" inputmode="numeric" min="0" step="1" data-f="full_count" value="0"></div>
				</div>
				<label>${__('Opened tins')}</label>
				<p class="text-muted small">${__('One line per opened tin, with roughly how much is left. Leave it blank only if you cannot tell.')}</p>
				<div class="irc-opened"></div>
				<button class="btn btn-default btn-sm" data-act="add-opened">+ ${__('Add an opened tin')}</button>
				<div class="irc-row">
					<div><label>${__('Supplier (if on the tin)')}</label><input class="form-control" data-f="supplier_name"></div>
					<div><label>${__('Lot (if on the tin)')}</label><input class="form-control" data-f="supplier_lot"></div>
				</div>
				<div class="irc-row">
					<div><label>${__('Expiry (if on the tin)')}</label><input class="form-control" type="date" data-f="expiry_date"></div>
					<div><label>${__('Counted on')}</label><input class="form-control" type="date" data-f="observed_on" value="${esc(d.today)}" max="${esc(d.today)}"></div>
				</div>
				<label>${__('Note')}</label><input class="form-control" data-f="notes">
				<label class="irc-check"><input type="checkbox" data-f="verified"> ${__('I counted these tins myself, and none of them already has a VCL label.')}</label>
				<button class="btn btn-primary btn-lg irc-wide" data-act="register">${__('Register tins')}</button>
			</div>
			<div class="irc-result"></div>`);
		const draw = () => {
			$b.find('.irc-opened').html(this.opened.map((v, i) => `
				<div class="irc-opened-row"><span>${__('Tin')} ${i + 1}</span>
					<input class="form-control" type="number" inputmode="decimal" min="0" step="any" data-opened="${i}" value="${esc(v)}" placeholder="${__('left')}">
					<span data-f="uom"></span>
					<button class="btn btn-xs btn-default" data-del="${i}">${__('Remove')}</button></div>`).join(''));
			$b.find('[data-opened]').on('input', (e) => { this.opened[+e.target.dataset.opened] = e.target.value; });
			$b.find('[data-del]').on('click', (e) => { this.opened.splice(+e.currentTarget.dataset.del, 1); draw(); showUom(); });
		};
		const item = () => {
			const v = String($b.find('[data-f=item]').val() || '');
			const code = v.includes(' · ') ? v.split(' · ').pop() : v;
			return d.items.find((i) => i.name === code.trim());
		};
		const showUom = () => {
			const i = item();
			$b.find('[data-f=uom]').text(i ? i.stock_uom : '');
			// What the books hold of this ink in the Ink Room, and how much of it is already in labelled tins.
			$b.find('[data-f=stock]').html(i ? `
				<div><span>${__('In the books')}</span><b>${num(i.book_qty)} ${esc(i.stock_uom)}</b></div>
				<div><span>${__('In labelled tins')} (${i.tins})</span><b>${num(i.in_tins_qty)} ${esc(i.stock_uom)}</b></div>
				<div><span>${__('Not in any tin yet')}</span><b>${num(i.not_in_tins_qty)} ${esc(i.stock_uom)}</b></div>
				${i.unknown_tins ? `<small class="text-muted">${__('Opened tins with no estimate, left out of these figures: {0}', [i.unknown_tins])}</small>` : ''}` : '');
		};
		$b.find('[data-f=item]').on('change input', showUom);
		$b.find('[data-act=add-opened]').on('click', () => { this.opened.push(''); draw(); showUom(); });
		$b.find('[data-act=register]').on('click', () => this.register($b, item()));
		draw();
	}

	async register($b, item) {
		const f = (k) => $b.find(`[data-f=${k}]`);
		if (!item) return frappe.msgprint(__('Choose the ink from the list.'));
		if (!f('verified').prop('checked')) return frappe.msgprint(__('Tick the box to confirm you counted these tins.'));
		const form = {
			item_code: item.name, nominal_qty: f('nominal_qty').val(), full_count: f('full_count').val() || 0,
			opened: this.opened.map((v) => String(v).trim()), supplier_name: f('supplier_name').val(),
			supplier_lot: f('supplier_lot').val(), expiry_date: f('expiry_date').val(), notes: f('notes').val(),
			observed_on: f('observed_on').val(),
		};
		// The batch is kept until the server answers, so a retry after a lost answer reuses it
		// and cannot register the same tins twice.
		const key = 'irc-batch:' + frappe.session.user;
		const saved = JSON.parse(localStorage.getItem(key) || 'null');
		const same = saved && JSON.stringify(saved.form) === JSON.stringify(form);
		const batch = same ? saved.batch : uuid();
		localStorage.setItem(key, JSON.stringify({ batch, form }));
		const r = await this.call(IRC + 'register_group', { form: JSON.stringify({ ...form, batch }), physically_verified: 1 }, true);
		localStorage.removeItem(key);
		this.opened = [];
		await this.load();
		this.tab = 'register';
		this.render();
		this.$root.find('.irc-result').html(`
			<div class="irc-card irc-done">
				<b>${r.reused ? __('Already registered') : __('Registered')}: ${r.units.length} ${__('tins')}</b>
				<ul>${r.units.map((u) => `<li><code>${esc(u.name)}</code> ${esc(u.material)} · ${esc(u.spec)}</li>`).join('')}</ul>
				<button class="btn btn-primary" data-print="label">${__('Print labels (100 × 30 mm)')}</button>
				<button class="btn btn-default" data-print="a4">${__('Print on A4')}</button>
				<p class="text-muted small">${__('Stick one label on each tin straight away. Then tick them on tab 2.')}</p>
			</div>`);
		this.$root.find('[data-print]').on('click', (e) => this.print(r.sheet, e.currentTarget.dataset.print));
	}

	async print(sheet, format, name) {
		const win = window.open('', '_blank');
		if (!win) return frappe.msgprint(__('Allow pop-ups for this site to print labels.'));
		let r;
		try { r = await this.call(IRC + 'labels', { sheet, format, name }); } catch (e) { win.close(); throw e; }
		win.document.open(); win.document.write(r.html); win.document.close();
		setTimeout(() => { win.focus(); win.print(); }, 500);
	}

	// ------------------------------------------------------------ 2. Tick

	renderTick($b) {
		const open = this.showAll ? this.data.sheets : this.data.sheets.filter((s) => s.summary.unchecked);
		$b.html(`
			<div class="irc-card irc-row">
				<div><label>${__('Checked by')}</label><input class="form-control" data-f="signed_by" value="${esc(this.signedBy || frappe.session.user_fullname || '')}"></div>
				<div><label>${__('Date')}</label><input class="form-control" type="date" data-f="signed_on" value="${esc(this.signedOn || this.data.today)}" max="${esc(this.data.today)}"></div>
			</div>
			<label class="irc-check"><input type="checkbox" data-f="all" ${this.showAll ? 'checked' : ''}> ${__('Show sheets already ticked')}</label>
			${open.length ? '' : `<p>${__('Every Ink Room sheet is ticked.')}</p>`}
			${open.map((s) => this.sheetHtml(s)).join('')}`);
		$b.find('[data-f=all]').on('change', (e) => { this.showAll = e.target.checked; this.renderTick($b); });
		$b.find('[data-f=signed_by]').on('input', (e) => { this.signedBy = e.target.value; });
		$b.find('[data-f=signed_on]').on('input', (e) => { this.signedOn = e.target.value; });
		$b.find('[data-outcome]').on('click', (e) => {
			const el = e.currentTarget; const t = this.ticks[el.dataset.sheet] = this.ticks[el.dataset.sheet] || {};
			t[el.dataset.tag] = { ...(t[el.dataset.tag] || {}), outcome: el.dataset.outcome };
			this.renderTick($b);
		});
		$b.find('[data-note]').on('input', (e) => {
			const el = e.target; const t = this.ticks[el.dataset.sheet] = this.ticks[el.dataset.sheet] || {};
			t[el.dataset.note] = { ...(t[el.dataset.note] || {}), note: el.value };
		});
		$b.find('[data-save]').on('click', (e) => this.saveTicks(e.currentTarget.dataset.save));
		$b.find('[data-reprint]').on('click', (e) => this.print(e.currentTarget.dataset.reprint, 'label'));
	}

	sheetHtml(s) {
		const t = this.ticks[s.reference] || {};
		const sm = s.summary;
		return `<div class="irc-card">
			<div class="irc-sheet-head"><b>${esc(s.units[0] ? s.units[0].material : '')}</b>
				<span class="text-muted">${__('Registered')} ${esc(frappe.datetime.str_to_user(s.observed_on))} · ${sm.units} ${__('tins')} · ${sm.unchecked} ${__('to tick')}</span></div>
			${s.units.map((u) => {
				const chosen = (t[u.name] && t[u.name].outcome) || u.count_outcome || '';
				const note = (t[u.name] && t[u.name].note != null) ? t[u.name].note : '';
				return `<div class="irc-tin">
					<div><code>${esc(u.name)}</code><br><small>${esc(u.spec)}${u.count_outcome ? ' · ' + __('last') + ': ' + esc(u.count_outcome) + ' (' + esc(u.count_signed_by) + ')' : ''}</small></div>
					<div class="irc-outcomes">${OUTCOMES.map(([v, l]) => `<button class="btn ${chosen === v ? (v === 'Present' ? 'btn-success' : 'btn-warning') : 'btn-default'}" data-sheet="${esc(s.reference)}" data-tag="${esc(u.name)}" data-outcome="${v}">${l}</button>`).join('')}</div>
					${chosen && chosen !== 'Present' ? `<input class="form-control input-sm" placeholder="${__('Why? (required)')}" data-sheet="${esc(s.reference)}" data-note="${esc(u.name)}" value="${esc(note)}">` : ''}
				</div>`;
			}).join('')}
			<button class="btn btn-primary irc-wide" data-save="${esc(s.reference)}">${__('Save ticks and sign off')}</button>
			<button class="btn btn-default btn-sm" data-reprint="${esc(s.reference)}">${__('Reprint labels')}</button>
		</div>`;
	}

	async saveTicks(ref) {
		const sheet = this.data.sheets.find((s) => s.reference === ref);
		const t = this.ticks[ref] || {};
		const rows = sheet.units.filter((u) => t[u.name] && t[u.name].outcome)
			.map((u) => ({ name: u.name, modified: u.modified, outcome: t[u.name].outcome, note: t[u.name].note || '' }));
		if (!rows.length) return frappe.msgprint(__('Tick at least one tin.'));
		const signed_by = (this.signedBy || frappe.session.user_fullname || '').trim();
		if (!signed_by) return frappe.msgprint(__('Enter who checked the tins.'));
		const signed_on = this.signedOn || this.data.today;
		// Same idea as Register: one ID per save, kept until the server answers.
		const key = 'irc-tick:' + ref;
		const payload = { reference: ref, signed_by, signed_on, rows };
		const saved = JSON.parse(localStorage.getItem(key) || 'null');
		const sheet_id = saved && JSON.stringify(saved.payload) === JSON.stringify(payload) ? saved.sheet_id : 'INK-TICK-' + uuid();
		localStorage.setItem(key, JSON.stringify({ sheet_id, payload }));
		await this.call(IRC + 'tick', { sheet_id, sheet: ref, signed_by, signed_on, rows: JSON.stringify(rows) }, true);
		localStorage.removeItem(key);
		delete this.ticks[ref];
		frappe.show_alert({ message: __('Ticks saved'), indicator: 'green' });
		await this.load();
	}

	// ------------------------------------------------------------ 3. Book (Tanuj)

	renderBook($b) {
		const k = this.book;
		const routeText = {
			'Not counted': __('No tins counted yet'), 'Tick first': __('Tick every tin first'),
			'Nothing to book': __('No tin present'), Matches: __('Tins match the books'),
			Opening: __('Books hold none: opening draft'), Reconcile: __('Set the books to the tins'),
			'In draft': __('Draft waiting for you'), Done: __('Done'),
		};
		$b.html(`
			<div class="irc-card">
				<p>${__('For each ink: what the books hold in {0}, how much of it is in labelled tins (purchase tins already received, plus the tins counted here), and how much is in no tin. Once every tin of an ink is ticked:', [esc(k.warehouse)])}</p>
				<ul>
					<li>${__('Books hold none: enter the rate and prepare the opening draft.')}</li>
					<li>${__('Books and tins differ: tick the ink and open a Stock Reconciliation that sets the books to what the tins hold. Held tins are left out.')}</li>
				</ul>
				<label>${__('Posting date')}</label><input class="form-control irc-narrow" type="date" data-f="posting_date" value="${esc(k.today)}" max="${esc(k.today)}">
			</div>
			<div class="irc-card irc-scroll"><table class="table table-condensed">
				<thead><tr><th></th><th>${__('Ink')}</th><th>${__('In the books')}</th><th>${__('In labelled tins')}</th><th>${__('In no tin')}</th><th>${__('Books become')}</th><th>${__('Next')}</th></tr></thead>
				<tbody>${k.rows.map((r) => `<tr>
					<td>${r.route === 'Reconcile' && !r.blockers.length ? `<input type="checkbox" data-rec="${esc(r.item_code)}">` : ''}</td>
					<td><b>${esc(r.item_name)}</b><br><small>${esc(r.item_code)}</small></td>
					<td>${num(r.book_qty)} ${esc(r.stock_uom)}</td>
					<td>${num(r.in_tins_qty)}<br><small class="text-muted">${r.po_tins ? `${r.po_tins} ${__('purchase')}, ` : ''}${r.present} ${__('counted')}${r.held ? `, ${r.held} ${__('held')}` : ''}${r.not_found ? `, ${r.not_found} ${__('not found')}` : ''}${r.unticked ? `, <b>${r.unticked} ${__('to tick')}</b>` : ''}</small></td>
					<td class="${r.not_in_tins_qty ? 'text-danger' : ''}">${num(r.not_in_tins_qty)}</td>
					<td>${['Reconcile', 'Opening'].includes(r.route) ? num(r.route === 'Opening' ? r.counted_qty : r.target_qty) : ''}</td>
					<td>${esc(routeText[r.route] || r.route)}
						${r.blockers.map((x) => `<div class="text-danger small">${esc(x)}</div>`).join('')}
						${r.drafts.map((x) => `<div><a href="/app/stock-reconciliation/${encodeURIComponent(x)}">${esc(x)}</a></div>`).join('')}
						${r.route === 'Opening' && !r.blockers.length ? `<div class="irc-opening"><input class="form-control input-sm" type="number" step="any" min="0" placeholder="${__('Rate per {0}', [esc(r.stock_uom)])}" data-rate="${esc(r.item_code)}"><button class="btn btn-xs btn-primary" data-open="${esc(r.item_code)}">${__('Prepare opening draft')}</button></div>` : ''}
					</td></tr>`).join('')}</tbody></table>
				${k.rows.length ? '' : `<p>${__('No ink in the Ink Room yet.')}</p>`}
			</div>
			<button class="btn btn-primary" data-act="reconcile">${__('Open Stock Reconciliation for ticked inks')}</button>
			<p class="text-muted small">${esc(k.notice)}</p>`);
		const date = () => $b.find('[data-f=posting_date]').val();
		$b.find('[data-open]').on('click', async (e) => {
			const code = e.currentTarget.dataset.open;
			const rate = $b.find(`[data-rate="${CSS.escape(code)}"]`).val();
			if (!(Number(rate) > 0)) return frappe.msgprint(__('Enter the valuation rate for {0}.', [code]));
			const key = 'irc-opening:' + code;
			const keep = JSON.parse(localStorage.getItem(key) || 'null');
			const request_id = keep && keep.rate === rate && keep.date === date() ? keep.id : 'INK-OPEN-' + uuid();
			localStorage.setItem(key, JSON.stringify({ id: request_id, rate, date: date() }));
			const r = await this.call(IRC + 'book_opening', { request_id, item_code: code, rate, posting_date: date() }, true);
			localStorage.removeItem(key);
			frappe.msgprint(__('Draft {0} is ready to check and submit.', [`<a href="/app/stock-reconciliation/${encodeURIComponent(r.voucher_name)}">${esc(r.voucher_name)}</a>`]));
			this.load();
		});
		$b.find('[data-act=reconcile]').on('click', async () => {
			const codes = $b.find('[data-rec]:checked').map((_, el) => el.dataset.rec).get();
			if (!codes.length) return frappe.msgprint(__('Tick the inks to reconcile.'));
			const r = await this.call(IRC + 'reconcile_lines', { item_codes: JSON.stringify(codes) }, true);
			const open = () => this.openReconciliation(r, date());
			if (r.held.length) {
				frappe.confirm(__('Held tins are left out of the counted quantity: {0}. Continue?',
					[r.held.map((h) => `${esc(h.item_code)} ${h.held} (${num(h.held_qty)})`).join(', ')]), open);
			} else open();
		});
	}

	openReconciliation(r, posting_date) {
		// An unsaved form, filled in without running the item triggers (they would overwrite the
		// quantity with today's book balance). Tanuj checks, saves and submits it.
		frappe.model.with_doctype('Stock Reconciliation', () => {
			const doc = frappe.model.get_new_doc('Stock Reconciliation');
			Object.assign(doc, { company: r.company, purpose: 'Stock Reconciliation', posting_date, set_warehouse: r.warehouse });
			if (posting_date !== r.posting_date) doc.set_posting_time = 1;
			r.lines.forEach((l) => Object.assign(frappe.model.add_child(doc, 'items'),
				{ item_code: l.item_code, warehouse: l.warehouse, qty: l.qty, valuation_rate: l.valuation_rate }));
			frappe.set_route('Form', 'Stock Reconciliation', doc.name);
		});
	}
}

const IRC_CSS = `
.irc { max-width: 860px; }
.irc-where { font-weight: 600; margin: 4px 0 8px; }
.irc-tabs { display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 12px; }
.irc-tabs .btn { flex: 1; min-height: 44px; font-size: 15px; }
.irc-card { background: var(--card-bg, #fff); border: 1px solid var(--border-color, #ddd); border-radius: 8px; padding: 12px; margin-bottom: 12px; }
.irc-card label { margin-top: 8px; display: block; }
.irc-row { display: flex; gap: 10px; flex-wrap: wrap; }
.irc-row > div { flex: 1; min-width: 140px; }
.irc-check { display: flex !important; gap: 8px; align-items: flex-start; font-weight: normal; margin: 12px 0 !important; }
.irc-check input { width: 22px; height: 22px; flex: none; }
.irc-wide { width: 100%; min-height: 48px; margin: 8px 0; }
.irc-narrow { max-width: 200px; }
.irc-opened-row { display: flex; gap: 8px; align-items: center; margin-bottom: 6px; }
.irc-opened-row input { max-width: 140px; }
.irc-sheet-head { display: flex; flex-direction: column; margin-bottom: 8px; }
.irc-tin { border-top: 1px solid var(--border-color, #eee); padding: 8px 0; }
.irc-outcomes { display: flex; gap: 6px; margin: 6px 0; }
.irc-outcomes .btn { flex: 1; min-height: 44px; }
.irc-done ul { padding-left: 18px; }
.irc-scroll { overflow-x: auto; }
.irc-opening { display: flex; gap: 6px; margin-top: 4px; }
.irc-opening input { max-width: 130px; }
.irc-notice { margin-top: 12px; }
.irc-stock { margin: 8px 0; }
.irc-stock div { display: flex; justify-content: space-between; padding: 4px 8px; background: var(--subtle-fg, #f4f5f7); border-radius: 4px; margin-bottom: 4px; }
`;
