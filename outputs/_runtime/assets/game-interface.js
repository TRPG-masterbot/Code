() => {
    window.__trpgUI?.dispose();
    const root = document.querySelector('.gradio-container');
    const status = document.querySelector('#game-statusbar');
    if (!root || !status) return {dispose() {}};
    const notices = {quests:new Set(),inventory:new Set(),learned:new Set()};
    const events = [];
    let session = null, previous = null, frame = 0, disposed = false;
    let battlePreference = null, diceExpanded = false;
    const stamp = () => new Date().toISOString();
    const log = row => {events.push({at:stamp(),...row}); if(events.length>60) events.shift();};
    const visible = node => Boolean(node?.getClientRects().length && getComputedStyle(node).visibility !== 'hidden');
    const activeCategory = () => visible(document.querySelector('#game-quest')) ? 'quests'
        : visible(document.querySelector('#game-inventory')) ? 'inventory'
        : visible(document.querySelector('#game-known-actions')) ? 'learned' : null;
    const labels = {quests:['퀘스트'],inventory:['현재 상태','가방'],learned:['알아낸 정보']};
    const detailButton = (parent, kind, expanded) => {
        let button = parent.querySelector(':scope > button[data-ui-disclosure="'+kind+'"]');
        if (!button) {
            button = document.createElement('button');
            button.type = 'button';
            button.className = 'game-ui-detail-toggle';
            button.dataset.uiDisclosure = kind;
            parent.append(button);
        }
        const text = expanded ? '접기' : '자세히';
        if (button.textContent !== text) button.textContent = text;
        button.setAttribute('aria-expanded', String(expanded));
        button.setAttribute('aria-label', (kind==='battle' ? '적 정보' : '직전 판정')+' '+text);
        return button;
    };
    const paintCompactPanels = () => {
        const board = document.querySelector('#game-battle .encounter-board');
        if (board) {
            const expanded = battlePreference ?? innerWidth > 650;
            board.dataset.expanded = String(expanded);
            const header = board.querySelector('.encounter-heading');
            if (header) detailButton(header, 'battle', expanded);
        }
        const result = document.querySelector('#game-dice .dice-result');
        if (result) {
            result.dataset.expanded = String(diceExpanded);
            detailButton(result, 'dice', diceExpanded);
        }
    };
    const paintBadges = () => {
        const active = activeCategory();
        if (active && notices[active].size) {
            log({kind:'notification_read',category:active,count:notices[active].size});
            notices[active].clear();
        }
        for (const button of root.querySelectorAll('[role="tab"],.tab-nav>button')) {
            const label = button.dataset.gameBaseLabel || [...button.childNodes]
                .filter(node=>node.nodeType===Node.TEXT_NODE).map(node=>node.textContent).join('').trim()
                || button.textContent.trim();
            if (!button.dataset.gameBaseLabel) button.dataset.gameBaseLabel = label;
            const category = Object.keys(labels).find(key=>labels[key].includes(label));
            if (!category) continue;
            button.dataset.noticeCategory = category;
            const count = notices[category].size;
            let badge = button.querySelector('.game-tab-notice');
            if (!count) {if(badge) badge.remove(); continue;}
            if (!badge) {badge=document.createElement('span');badge.className='game-tab-notice';button.append(badge);}
            const text = String(Math.min(count,99));
            if (badge.textContent!==text) badge.textContent=text;
            badge.title='새 항목 '+text+'개';
            badge.setAttribute('aria-label', '새 항목 '+text+'개');
        }
    };
    const read = () => {
        frame=0;
        const marker = status.querySelector('[data-game-interface]');
        if (marker) {
            try {
                const packet=JSON.parse(marker.dataset.gameInterface);
                if (typeof packet.session==='string') {
                    if (packet.session!==session) {
                        session=packet.session; previous=null;
                        battlePreference=null; diceExpanded=false;
                        Object.values(notices).forEach(set=>set.clear());
                        log({kind:'notification_baseline',session});
                    }
                    if (previous) for(const category of Object.keys(notices)) {
                        const old=previous[category]||{}, next=packet[category]||{};
                        for(const [id,value] of Object.entries(next)) {
                            const changed=category==='inventory' ? Number(value)>Number(old[id]||0)
                                : !(id in old) || value!==old[id];
                            if(changed && !notices[category].has(id)) {
                                notices[category].add(id);
                                log({kind:'notification_new',category,id});
                            }
                        }
                    }
                    previous=packet;
                }
            } catch(error) {log({kind:'state_parse_error',message:String(error)});}
        }
        paintBadges();
        paintCompactPanels();
    };
    const schedule=()=>{if(!disposed&&!frame)frame=requestAnimationFrame(read);};
    const onClick=event=>{
        const target=event.target instanceof Element ? event.target : event.target?.parentElement;
        const disclosure=target?.closest('button[data-ui-disclosure]');
        if(disclosure && root.contains(disclosure)) {
            const expanded=disclosure.getAttribute('aria-expanded')==='true';
            if(disclosure.dataset.uiDisclosure==='battle') battlePreference=!expanded;
            else diceExpanded=!expanded;
            log({kind:'panel_toggle',panel:disclosure.dataset.uiDisclosure,expanded:!expanded});
            paintCompactPanels();
            window.dispatchEvent(new Event('resize'));
            return;
        }
        const card=target?.closest('button[data-map-target]');
        if(card&&root.contains(card)) {
            if(card.disabled) return;
            const field=document.querySelector('#game-map-target textarea');
            const go=document.querySelector('#game-map-commit');
            if(!field||!go) {log({kind:'map_control_missing'});return;}
            const id=card.dataset.mapTarget;
            field.value=id;
            field.dispatchEvent(new InputEvent('input',{bubbles:true,inputType:'insertText',data:id}));
            log({kind:'map_card_click',control_id:card.id,target:id});
            requestAnimationFrame(()=>requestAnimationFrame(()=>{if(!disposed)go.click();}));
        }
        if(target?.closest('[role="tab"],.tab-nav>button')) {
            requestAnimationFrame(()=>requestAnimationFrame(schedule));
        }
    };
    const observer=new MutationObserver(schedule);
    observer.observe(status,{subtree:true,childList:true,attributes:true});
    const tabs=document.querySelector('#game-main-tabs');
    if(tabs)observer.observe(tabs,{subtree:true,childList:true,attributes:true,attributeFilter:['style','hidden','aria-selected']});
    root.addEventListener('click',onClick);
    window.addEventListener('resize',schedule);
    schedule();
    const controls=()=>['game-copy-plain','game-copy-conversation','game-message','game-mark-action',
        'game-send-message','game-map-target','game-map-commit','game-plan-method','game-plan-commit']
        .map(id=>{const node=document.getElementById(id),rect=node?.getBoundingClientRect();
            return {id,present:Boolean(node),visible:visible(node),rect:rect?{x:rect.x,y:rect.y,width:rect.width,height:rect.height}:null};});
    const dispose=()=>{disposed=true;observer.disconnect();root.removeEventListener('click',onClick);window.removeEventListener('resize',schedule);if(frame)cancelAnimationFrame(frame);};
    const api={dispose,diagnostics:()=>({schema:'trpg_ui_feedback.v1',session,captured_at:stamp(),
        viewport:{width:innerWidth,height:innerHeight,device_pixel_ratio:devicePixelRatio,
            document_width:document.documentElement.scrollWidth,document_height:document.documentElement.scrollHeight},
        controls:controls(),panels:{battle_expanded:document.querySelector('#game-battle .encounter-board')?.dataset.expanded,
            dice_expanded:document.querySelector('#game-dice .dice-result')?.dataset.expanded},
        unread:Object.fromEntries(Object.entries(notices).map(([key,set])=>[key,set.size])),events:events.slice()})};
    window.__trpgUI=api;
    return api;
}
