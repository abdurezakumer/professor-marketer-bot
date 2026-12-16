from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID


USER_MINI_APP_HTML = r'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="color-scheme" content="dark"><meta name="theme-color" content="#0b1220"><title>Professor · My Space</title>
<style nonce="__NONCE__">
:root{font-family:Inter,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;color:#eef4ff;background:#09111e;font-size:15px;--muted:#91a3bb;--line:#25344a;--card:#121e2e;--aqua:#62dfc1;--blue:#82a9ff;--gold:#f1c878;--red:#ff7b85}*{box-sizing:border-box}body{margin:0;background:radial-gradient(ellipse at 5% -10%,#12344a 0,transparent 40%),radial-gradient(ellipse at 110% 0,#252343 0,transparent 32%),#09111e;min-height:100vh;padding:env(safe-area-inset-top) 14px calc(78px + env(safe-area-inset-bottom))}.shell{max-width:780px;margin:auto}.top{display:flex;align-items:center;justify-content:space-between;padding:20px 3px 15px}.brand{display:flex;align-items:center;gap:12px}.logo{width:44px;height:44px;border-radius:16px;display:grid;place-items:center;font-size:22px;background:linear-gradient(145deg,#1b887f,#375ec0);box-shadow:0 8px 26px #0a04084f}.brand h1{font-size:17px;margin:0;font-weight:750}.brand p{margin:4px 0 0;font-size:12px;color:var(--muted)}.iconbtn{border:1px solid var(--line);background:#111c2b;color:#dce9ff;padding:10px;border-radius:14px;font-size:17px}.hero{position:relative;overflow:hidden;border:1px solid #2c4960;border-radius:24px;padding:22px;margin-bottom:14px;background:linear-gradient(120deg,#163549e8,#192b4be8 62%,#33264bdf);box-shadow:0 16px 45px #02081566}.hero:after{content:"";position:absolute;width:160px;height:160px;border:1px solid #ffffff17;border-radius:50%;right:-42px;top:-74px;box-shadow:0 0 0 25px #ffffff08,0 0 0 52px #ffffff05}.eyebrow{font-size:11px;letter-spacing:.15em;text-transform:uppercase;color:#b9d4ef}.hero h2{font-size:24px;margin:9px 0 7px;letter-spacing:-.025em}.hero p{color:#c7d4e7;margin:0;max-width:540px;line-height:1.5}.role{display:inline-flex;align-items:center;gap:6px;padding:6px 10px;margin-top:15px;border-radius:99px;background:#0a1729a8;border:1px solid #ffffff23;color:#d8e6ff;font-size:11px;text-transform:uppercase;letter-spacing:.08em}.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:11px;margin-bottom:14px}.card{background:linear-gradient(160deg,#152234,#101b2a);border:1px solid var(--line);border-radius:19px;padding:16px;box-shadow:0 9px 30px #00000018}.card h3{font-size:14px;margin:0 0 12px}.metric{font-size:24px;font-weight:760;letter-spacing:-.02em}.muted{color:var(--muted);font-size:12px;line-height:1.5}.tag{display:inline-block;border:1px solid #334760;border-radius:99px;color:#c3d2e6;font-size:10px;padding:5px 8px;text-transform:uppercase;letter-spacing:.07em}.good{color:var(--aqua)}.gold{color:var(--gold)}.primary{background:linear-gradient(120deg,#208d84,#3d70cf)!important;border:0!important;color:white!important;font-weight:700}.button,button{border:1px solid #30435a;background:#1a293c;color:#e8f0fd;border-radius:13px;padding:11px 14px;font-weight:650;font-size:13px;cursor:pointer;transition:transform .12s,border-color .12s}.button:active,button:active{transform:scale(.98)}button:disabled{opacity:.45;cursor:not-allowed}.actions{display:flex;gap:8px;flex-wrap:wrap;margin-top:12px}.wide{width:100%}.formgrid{display:grid;grid-template-columns:1fr 1fr;gap:10px}.field{display:flex;flex-direction:column;gap:6px;margin:10px 0}.field label{font-size:11px;color:#bdcbe0;font-weight:650}.field input,.field select,.field textarea{width:100%;min-height:44px;padding:11px 12px;background:#091422;border:1px solid #34445b;border-radius:12px;color:#eff5ff;font:inherit;outline:none}.field input:focus,.field select:focus,.field textarea:focus{border-color:var(--aqua);box-shadow:0 0 0 3px #49ccb21e}.field small{color:var(--muted);font-size:11px;line-height:1.45}.section-title{display:flex;align-items:center;justify-content:space-between;margin:19px 2px 10px}.section-title h2{font-size:17px;margin:0}.list{display:grid;gap:9px}.item{padding:14px;border:1px solid var(--line);background:#111d2c;border-radius:15px}.itemtop{display:flex;justify-content:space-between;align-items:center;gap:8px}.itemtitle{font-weight:700}.progress{height:7px;border-radius:9px;background:#25344a;overflow:hidden;margin:11px 0 7px}.bar{height:100%;border-radius:9px;background:linear-gradient(90deg,#48c9b1,#719cff)}.empty{padding:22px;text-align:center;color:var(--muted);border:1px dashed #34445a;border-radius:16px;line-height:1.55}.note{display:none;margin:12px 0;padding:12px 14px;border:1px solid #345b70;background:#102738;border-radius:13px;line-height:1.45;color:#c8e9ff}.note.show{display:block}.note.error{border-color:#663a48;background:#301c28;color:#ffd9dd}.hidden{display:none!important}.bottom{position:fixed;bottom:0;left:0;right:0;padding:10px 12px calc(10px + env(safe-area-inset-bottom));background:#0a1220eF;backdrop-filter:blur(18px);border-top:1px solid #27364b;z-index:5}.nav{display:flex;gap:6px;max-width:780px;margin:auto}.nav button{flex:1;padding:9px 3px;border-color:transparent;background:transparent;color:#9aabc1;font-size:11px}.nav button.active{color:#86e5ce;background:#183235}.spinner{width:24px;height:24px;border:2px solid #263951;border-top-color:var(--aqua);border-radius:50%;animation:spin .8s linear infinite;margin:28px auto}@keyframes spin{to{transform:rotate(360deg)}}@media(max-width:430px){.top{padding-top:15px}.hero{padding:19px}.hero h2{font-size:22px}.grid{gap:8px}.card{padding:13px}.metric{font-size:21px}.formgrid{grid-template-columns:1fr}.nav button{font-size:10px}.nav button span{display:block;font-size:16px;margin-bottom:3px}}
</style></head><body><div class="shell"><header class="top"><div class="brand"><div class="logo">✦</div><div><h1>Professor · My Space</h1><p>Your learning, balance and rewards</p></div></div><button id="refresh" class="iconbtn" aria-label="Refresh">↻</button></header><div id="notice" class="note"></div><main id="view"><div class="spinner"></div></main></div>
<nav class="bottom"><div id="nav" class="nav"></div></nav>
<script nonce="__NONCE__" src="https://telegram.org/js/telegram-web-app.js"></script><script nonce="__NONCE__">
const tg=window.Telegram?.WebApp,view=document.getElementById('view'),notice=document.getElementById('notice'),nav=document.getElementById('nav');let state=null,tab='home';const tabs=[['home','⌂','Home'],['projects','▤','Projects'],['referrals','♧','Rewards'],['account','◉','Account']];
function el(tag,cls='',value){const x=document.createElement(tag);if(cls)x.className=cls;if(value!==undefined)x.textContent=String(value??'');return x}function button(label,fn,cls=''){const x=el('button',cls,label);x.type='button';x.onclick=fn;return x}function field(label,name,type='text',value='',hint=''){const w=el('div','field'),l=el('label','',label),i=el('input');i.name=name;i.type=type;i.value=value??'';w.append(l,i);if(hint)w.append(el('small','',hint));return w}function card(title,content){const c=el('section','card');c.append(el('h3','',title));if(content)c.append(content);return c}function money(v,c='ETB'){let n=Number(v||0);return `${n.toLocaleString(undefined,{minimumFractionDigits:2,maximumFractionDigits:2})} ${c}`}function statusName(s){return String(s||'').replaceAll('_',' ').toLowerCase().replace(/\b\w/g,x=>x.toUpperCase())}function flash(text,isError=false){notice.textContent=text;notice.className='note show'+(isError?' error':'');window.scrollTo({top:0,behavior:'smooth'});setTimeout(()=>notice.classList.remove('show'),5200)}async function call(path,payload={}){if(!tg?.initData)throw new Error('Open this page from the bot in Telegram.');const r=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({init_data:tg.initData,...payload})});let data={};try{data=await r.json()}catch{}if(!r.ok)throw new Error(data.error||'Could not complete the request.');return data}async function act(action,params={}){return call('/api/user/action',{action,params})}function renderNav(){nav.replaceChildren();for(const [key,icon,label] of tabs){const b=button('',()=>openTab(key));b.append(el('span','',icon),document.createTextNode(label));if(tab===key)b.classList.add('active');nav.append(b)}}function progress(p){const wrap=el('div','progress'),bar=el('div','bar');bar.style.width=`${Math.max(0,Math.min(100,Number(p||0)))}%`;wrap.append(bar);return wrap}function hero(title,subtitle,role){const h=el('section','hero');h.append(el('div','eyebrow','A calmer way to stay on track'),el('h2','',title),el('p','',subtitle),el('span','role','✦ '+statusName(role)));return h}function projectCard(p){const c=el('article','item'),top=el('div','itemtop');top.append(el('div','itemtitle',p.project_title||p.service_type||'Project'),el('span','tag',statusName(p.status)));c.append(top,el('p','muted',`${p.project_code||''} | ${statusName(p.service_type)}${p.deadline?' | Due '+p.deadline:''}`),progress(p.progress_percent),el('p','muted',`${Number(p.progress_percent||0)}% complete`));c.append(button('View progress updates',async()=>{try{showProjectDetail(await act('project.detail',{id:p.id}))}catch(e){flash(e.message,true)}},'wide'));return c}function showProjectDetail(data){const p=data.project||{};view.replaceChildren(hero(p.project_title||p.project_code||'Project updates',`${p.project_code||''} | ${statusName(p.service_type)}`,state.role));const summary=card('Current progress',el('p','muted',`${statusName(p.status)} | ${Number(p.progress_percent||0)}% complete${p.deadline?' | Due '+p.deadline:''}`));summary.append(progress(p.progress_percent));view.append(summary,section('Latest updates'));const events=data.events||[];if(!events.length)view.append(empty('No progress updates have been posted yet.'));else{const box=el('div','list');for(const item of events){const row=el('article','item');row.append(el('div','itemtitle',statusName(item.event_type)),el('p','muted',item.note||'Status updated'),el('small','muted',String(item.created_at||'').slice(0,16).replace('T',' ')));box.append(row)}view.append(box)}view.append(button('Back to projects',()=>openTab('projects')))}function labelledMetric(label,value,cls=''){const wrap=el('div','');wrap.append(el('span','muted',label));wrap.append(el('strong',cls,value));return wrap}function empty(text){return el('div','empty',text)}function section(title){const h=el('div','section-title');h.append(el('h2','',title));return h}
async function load(){view.replaceChildren(el('div','spinner'));state=await call('/api/user/dashboard');if(state.role==='admin'){tab='home'}renderNav();await openTab(tab)}async function openTab(key){tab=key;renderNav();view.replaceChildren();if(!state){await load();return}if(state.role==='admin'){view.append(hero('Welcome back','Your administrator tools are ready in the Admin Mini App.','administrator'));const c=card('Admin workspace',el('p','muted','Manage campaigns, customers, wallet reviews, content and projects in your protected admin dashboard.'));c.append(button('Open Admin Dashboard',()=>location.assign('/admin'),'primary wide'));view.append(c);return}if(key==='home')homePage();if(key==='projects')projectsPage();if(key==='referrals')referralsPage();if(key==='account')accountPage()}
function homePage(){const name=tg?.initDataUnsafe?.user?.first_name||'there';view.append(hero(`Hello, ${name} 👋`,'A clear view of your work, system coins and referral rewards.',state.role));const g=el('div','grid'),coins=card('🪙 System coins',el('div','metric good',Number(state.wallet_balance||0).toLocaleString())),earned=Number(state.referral_balances?.reduce((a,r)=>a+Number(r.available_balance||0),0)||0),ref=card('💸 Available commission',el('div','metric gold',money(earned)));coins.append(el('p','muted','Ready for project services.'));ref.append(el('p','muted','Earned from verified activity by your referrals.'));g.append(coins,ref);const pc=card('📚 Active projects',el('div','metric',String((state.projects?.items?.length||0)+(state.staff_projects?.items?.length||0))));pc.append(el('p','muted',state.role==='staff'?'Assigned to you':'In your workspace'));const acct=card('🏦 CBE payout account',el('div','metric',state.payout_profile?.account_details_masked||'Not set'));acct.append(el('p','muted',state.payout_profile?.has_password?'Password protected':'Add an account and withdrawal password'));g.append(pc,acct);view.append(g);view.append(section(state.role==='staff'?'Assigned work':'Recent projects'));const list=state.role==='staff'?state.staff_projects?.items:state.projects?.items;if(!list?.length)view.append(empty('Your project list will appear here when you start or receive a project.'));else{const box=el('div','list');for(const p of list.slice(0,3))box.append(projectCard(p));view.append(box)}const buttons=el('div','actions');buttons.append(button('View projects',()=>openTab('projects')),button('Manage CBE payout',()=>openTab('account')));view.append(buttons)}
async function projectsPage(){view.append(hero(state.role==='staff'?'Your assignments':'My projects',state.role==='staff'?'Track your active assignments and update progress from the bot.':'Follow each project from request to delivery.',state.role));if(state.role==='staff'){view.append(el('p','muted','Use the project conversation in Telegram to send detailed progress updates. Your assigned projects are shown here.'));const list=state.staff_projects?.items||[];if(!list.length)view.append(empty('No active assignments yet.'));else{const box=el('div','list');list.forEach(p=>box.append(projectCard(p)));view.append(box)}}else{const list=state.projects?.items||[];if(!list.length)view.append(empty('No projects yet. Start a project from the bot and it will appear here.'));else{const box=el('div','list');list.forEach(p=>box.append(projectCard(p)));view.append(box)}}}
function referralsPage(){view.append(hero('Your referral rewards','See available commission from verified payments by your referred customers.',state.role));const list=state.referral_balances||[];if(!list.length)view.append(empty('Referral commission will appear here after an eligible referred customer completes a verified payment.'));else{for(const r of list){const c=card(r.campaign_name||'Referral commission'),row=el('div','grid');row.append(labelledMetric('Available',money(r.available_balance,r.currency),'good'),labelledMetric('Minimum payout',money(r.minimum_withdrawal_amount,r.currency)));c.append(row,button('Manage CBE payout',()=>openTab('account'),'primary wide'));view.append(c)}}const leaders=state.referral_history||[];if(leaders.length){view.append(section('Recent referrals'));const box=el('div','list');for(const row of leaders.slice(0,5))box.append(el('article','item',`${row.referred_name||'Referred user'} | ${statusName(row.qualification_status)}`));view.append(box)}}
function accountPage(){view.append(hero('Payout and security','Register your bank account at CBE, protect requests with a private password, and follow each manual payout.',state.role));const p=state.payout_profile||{};const account=card('CBE bank account',el('p','muted',p.account_details_masked?`Saved account | ${p.account_details_masked}`:'No payout account saved. CBE is the only supported method.'));const form=el('form');form.append(field('Account holder name','account_holder','text','', 'Use the name registered with Commercial Bank of Ethiopia.'),field('CBE account number','account_number','text','','Digits only. Spaces and hyphens are accepted.'));form.append(button('Save CBE account',async()=>{const holder=form.elements.account_holder.value,number=form.elements.account_number.value;if(!holder||!number){flash('Enter the account holder name and CBE account number.',true);return}try{await act('payout.account.save',{account_holder:holder,account_number:number});form.reset();flash('CBE account saved securely.');await load()}catch(e){flash(e.message,true)}},'primary wide'));account.append(form);view.append(account);const pc=card('Withdrawal password',el('p','muted',p.has_password?'Password is set. Enter your current password to change it.':'Set a private password before requesting your first payout.'));const pf=el('form');if(p.has_password)pf.append(field('Current password','current_password','password','','Required to change your password.'));pf.append(field(p.has_password?'New password':'Create password','new_password','password','','10 to 128 characters, with at least one letter and one number.'));pf.append(button(p.has_password?'Update password':'Set withdrawal password',async()=>{const current=pf.elements.current_password?.value||'',next=pf.elements.new_password.value;if(!next){flash('Enter a new password.',true);return}try{await act('payout.password.set',{current_password:current,new_password:next});pf.reset();flash('Withdrawal password saved.');await load()}catch(e){flash(e.message,true)}},'primary wide'));pc.append(pf);view.append(pc);const rows=state.referral_balances||[];if(rows.length){const wc=card('Request a withdrawal',el('p','muted','Confirm with your withdrawal password. The requested balance is reserved while an administrator reviews the request and manually transfers it to your saved CBE account.'));const wf=el('form'),select=el('select');select.name='participant_id';for(const r of rows){const o=el('option','',`${r.campaign_name} | available ${money(r.available_balance,r.currency)}`);o.value=r.participant_id;select.append(o)}const wrap=el('div','field');wrap.append(el('label','','Commission balance'),select);wf.append(wrap,field('Amount (ETB)','amount','number','','Must meet the campaign minimum and available balance.'),field('Withdrawal password','password','password','','Used only to confirm this request.'));wf.append(button('Review and request payout',async()=>{const participant=select.value,amount=wf.elements.amount.value,password=wf.elements.password.value;if(!amount||!password){flash('Enter the amount and withdrawal password.',true);return}if(!confirm(`Request ${amount} ETB to your saved CBE account?`))return;try{const result=await act('payout.withdraw',{participant_id:participant,amount,password,idempotency_key:crypto.randomUUID()});wf.reset();flash(`Request received. Status: ${statusName(result.status)}. The team will review it.`);await load()}catch(e){flash(e.message,true)}},'primary wide'));wc.append(wf);view.append(wc)}else view.append(empty('Your withdrawal request form appears when your referral commission reaches the campaign minimum.'));const history=state.withdrawal_history?.items||[];view.append(section('Withdrawal history'));if(!history.length)view.append(empty('Your withdrawal requests will appear here with their review and payment status.'));else{const box=el('div','list');for(const row of history){const item=el('article','item'),top=el('div','itemtop');top.append(el('div','itemtitle',money(row.amount,row.currency)),el('span','tag',statusName(row.status)));item.append(top,el('p','muted',`CBE account ${row.account_masked||'ending unavailable'} | Request ${String(row.id||'').slice(0,8)}`),el('small','muted',String(row.paid_at||row.created_at||'').slice(0,16).replace('T',' ')));if(row.rejection_reason)item.append(el('p','muted',`Review note: ${row.rejection_reason}`));box.append(item)}view.append(box)}}
document.getElementById('refresh').onclick=()=>load();if(tg?.initData){tg.ready();tg.expand();tg.setHeaderColor?.('#09111e');tg.setBackgroundColor?.('#09111e')}load().catch(e=>{view.replaceChildren(empty(e.message||'Could not load your account. Close and reopen the Mini App from the bot.'))});
</script></body></html>'''


def _clean_int(value: object, default: int = 0) -> int:
    try:
        return max(0, min(int(value), 10_000))
    except (TypeError, ValueError):
        return default


async def _user_role(services: dict[str, Any], telegram_user_id: int) -> str:
    config = services["config"]
    if telegram_user_id in config.admin_ids:
        return "admin"
    if await services["academic_projects"].is_active_staff(telegram_user_id):
        return "staff"
    return "customer"


def _project_summary(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(row.get("id") or ""),
        "project_code": str(row.get("project_code") or ""),
        "service_type": str(row.get("service_type") or ""),
        "project_title": str(row.get("project_title") or ""),
        "status": str(row.get("status") or ""),
        "progress_percent": int(row.get("progress_percent") or 0),
        "deadline": str(row.get("deadline") or ""),
        "updated_at": str(row.get("updated_at") or row.get("created_at") or ""),
    }


async def _dashboard(services: dict[str, Any], telegram_user_id: int, role: str, page: int) -> dict[str, Any]:
    if role == "admin":
        return {"role": role, "demo_mode": bool(services["config"].demo_mode)}

    wallet = services["wallet"]
    projects = services["academic_projects"]
    result: dict[str, Any] = {
        "role": role,
        "demo_mode": bool(services["config"].demo_mode),
        "wallet_balance": str(await wallet.balance(telegram_user_id)),
        "wallet_entries": await wallet.ledger_for_user(telegram_user_id, page, 8),
        "projects": {},
        "staff_projects": {},
        "referral_balances": [],
        "referral_history": [],
        "withdrawal_history": [],
        "payout_profile": None,
    }
    rows, total = await projects.list_for_user(telegram_user_id, page, 10)
    result["projects"] = {"items": [_project_summary(row) for row in rows], "total": total}
    if role == "staff":
        staff_rows, staff_total = await projects.list_for_staff(telegram_user_id, page, 10)
        result["staff_projects"] = {"items": [_project_summary(row) for row in staff_rows], "total": staff_total}

    referrals = services["referrals"]
    balances = await referrals.commission_withdrawal_dashboard(telegram_user_id)
    result["referral_balances"] = [
        {
            "participant_id": str(row.get("participant_id") or ""),
            "campaign_name": str(row.get("campaign_name") or "Referral commission"),
            "currency": str(row.get("currency") or "ETB"),
            "available_balance": str(row.get("available_balance") or 0),
            "minimum_withdrawal_amount": str(row.get("minimum_withdrawal_amount") or 0),
        }
        for row in balances
        if str(row.get("currency") or "ETB").upper() == "ETB"
    ]
    result["payout_profile"] = await referrals.payout_profile(telegram_user_id)
    withdrawal_rows, withdrawal_total = await referrals.withdrawal_history_for_user(telegram_user_id, page, 10)
    result["withdrawal_history"] = {
        "items": [
            {
                "id": str(row.get("id") or ""),
                "amount": str(row.get("requested_amount") or 0),
                "currency": str(row.get("currency") or "ETB"),
                "status": str(row.get("status") or ""),
                "account_masked": str(row.get("payout_details_masked") or ""),
                "created_at": str(row.get("created_at") or ""),
                "paid_at": str(row.get("paid_at") or ""),
                "rejection_reason": str(row.get("rejection_reason") or "")[:300],
            }
            for row in withdrawal_rows
        ],
        "total": withdrawal_total,
    }
    history = await referrals.referral_history(telegram_user_id, 0)
    result["referral_history"] = [
        {
            "referred_name": str(row.get("referred_name") or "Telegram user"),
            "qualification_status": str(row.get("qualification_status") or "PENDING"),
        }
        for row in history[:8]
    ]
    return result


async def dispatch_user_action(
    services: dict[str, Any], telegram_user_id: int, action: str, params: dict[str, object],
) -> object:
    """Allowlisted customer/staff actions. User identity always comes from signed initData."""
    role = await _user_role(services, telegram_user_id)
    if action == "dashboard.get":
        return await _dashboard(services, telegram_user_id, role, _clean_int(params.get("page")))
    if role == "admin":
        raise ValueError("Open the Admin Mini App for administrator actions.")
    if action == "payout.account.save":
        return await services["referrals"].save_cbe_payout_account(
            telegram_user_id,
            str(params.get("account_holder") or ""),
            str(params.get("account_number") or ""),
        )
    if action == "payout.password.set":
        return await services["referrals"].set_withdrawal_password(
            telegram_user_id,
            str(params.get("new_password") or ""),
            str(params.get("current_password") or "") or None,
        )
    if action == "payout.withdraw":
        try:
            participant_id = UUID(str(params.get("participant_id") or ""))
            amount = Decimal(str(params.get("amount") or ""))
        except (InvalidOperation, ValueError) as exc:
            raise ValueError("Choose a valid commission balance and amount.") from exc
        if not amount.is_finite() or amount <= 0 or amount.as_tuple().exponent < -4:
            raise ValueError("Enter a positive ETB amount with up to four decimal places.")
        allowed = await services["referrals"].commission_withdrawal_dashboard(telegram_user_id)
        participant = next((row for row in allowed if str(row.get("participant_id")) == str(participant_id)), None)
        if not participant:
            raise ValueError("That referral balance is not available to this account.")
        if str(participant.get("currency") or "ETB").upper() != "ETB":
            raise ValueError("CBE withdrawals are available for ETB commission balances only.")
        if amount < Decimal(str(participant.get("minimum_withdrawal_amount") or 0)):
            raise ValueError("The amount is below the minimum withdrawal for this balance.")
        if amount > Decimal(str(participant.get("available_balance") or 0)):
            raise ValueError("The amount is higher than your available commission.")
        try:
            idempotency_key = UUID(str(params.get("idempotency_key") or "")) if params.get("idempotency_key") else None
        except ValueError as exc:
            raise ValueError("Refresh the payout form and try again.") from exc
        row = await services["referrals"].request_cbe_withdrawal(
            participant_id,
            telegram_user_id,
            amount,
            str(participant.get("currency") or "ETB"),
            str(params.get("password") or ""),
            idempotency_key,
        )
        return {
            "id": str(row.get("id") or ""),
            "requested_amount": str(row.get("requested_amount") or amount),
            "currency": str(row.get("currency") or "ETB"),
            "status": str(row.get("status") or "RESERVED"),
            "payout_method": "CBE",
            "payout_details_masked": str(row.get("payout_details_masked") or ""),
            "created_at": str(row.get("created_at") or ""),
        }
    if action == "project.detail":
        project_id = str(params.get("id") or "")[:64]
        project = (
            await services["academic_projects"].get_for_staff(project_id, telegram_user_id)
            if role == "staff"
            else await services["academic_projects"].get_for_user(project_id, telegram_user_id)
        )
        if not project:
            raise ValueError("Project not found.")
        events = await services["academic_projects"].events(project_id, 30)
        return {
            "project": _project_summary(project),
            "events": [
                {"event_type": str(row.get("event_type") or ""),
                 "note": str((row.get("details") or {}).get("note") or ""),
                 "created_at": str(row.get("created_at") or "")}
                for row in events
                if row.get("event_type") in {"PROGRESS_UPDATED", "PROJECT_DELIVERED", "STATUS_CHANGED"}
            ],
        }
    raise ValueError("That Mini App action is not available for this role.")
