() => {
    // 화면 연출만 담당하며 주사위·HP·게임 상태는 변경하지 않습니다.
    window.__trpgCombatFeedback?.dispose();
    const shell=document.querySelector('#game-story-shell'), status=document.querySelector('#game-statusbar');
    if(!shell||!status)return {dispose(){}};
    const layer=document.createElement('div');layer.className='combat-fx-layer';layer.setAttribute('aria-hidden','true');shell.append(layer);
    const reducedMotion=window.matchMedia('(prefers-reduced-motion: reduce)');
    const timers=new Set(), portraits=new Map(), seen=new Set(), history=[];
    let session=null, sequence=-1, epoch=-1, disposed=false, frame=0;
    const now=()=>new Date().toISOString();
    const viewport=()=>({width:innerWidth,height:innerHeight,scroll_x:scrollX,scroll_y:scrollY});
    const later=(callback,delay)=>{const id=setTimeout(()=>{timers.delete(id);if(!disposed)callback();},delay);timers.add(id);return id;};
    const rememberPortraits=()=>{
        for(const node of shell.querySelectorAll('.enemy-token[data-enemy-id]')){
            if(!node.dataset.enemyId)continue;
            const copy=node.cloneNode(true);
            copy.classList.remove('combat-enemy-hit','combat-enemy-critical');
            copy.querySelectorAll('.combat-fx-number,.combat-hit-slash,.combat-hit-impact').forEach(item=>item.remove());
            portraits.set(node.dataset.enemyId,copy);
        }
        while(portraits.size>24)portraits.delete(portraits.keys().next().value);
    };
    const clear=()=>{
        timers.forEach(id=>clearTimeout(id));timers.clear();
        shell.classList.remove('combat-player-hurt','combat-player-critical-hurt');
        [...layer.children].forEach(node=>node.remove());
        shell.querySelectorAll('.combat-enemy-hit,.combat-enemy-critical').forEach(node=>node.classList.remove('combat-enemy-hit','combat-enemy-critical'));
        shell.querySelectorAll('.combat-fx-number,.combat-hit-slash,.combat-hit-impact').forEach(node=>node.remove());
    };
    const pulse=(node,name,duration)=>{node.classList.remove(name);void node.offsetWidth;node.classList.add(name);later(()=>node.classList.remove(name),duration);};
    const badge=(text,name,parent)=>{
        const node=document.createElement('span');node.className='combat-fx-number '+name;node.textContent=text;parent.append(node);
        later(()=>node.remove(),reducedMotion.matches?700:1000);return node;
    };
    const targetNode=(identifier,enemy)=>{
        const existing=[...shell.querySelectorAll('.enemy-token[data-enemy-id]')].find(node=>node.dataset.enemyId===identifier&&node.getClientRects().length);
        if(existing)return existing;
        const old=portraits.get(identifier);
        if(!old&&!enemy)return null;
        const ghost=old?old.cloneNode(true):document.createElement('div');
        ghost.classList.add('enemy-token','combat-last-target');ghost.classList.remove('is-out','combat-enemy-hit','combat-enemy-critical');
        if(!old){const name=document.createElement('b');name.textContent=enemy.name;ghost.append(name);}
        ghost.removeAttribute('data-enemy-id');ghost.dataset.effectTarget=identifier;layer.append(ghost);later(()=>ghost.remove(),1200);return ghost;
    };
    const visibleRect=node=>{
        if(!node?.isConnected||!node.getClientRects().length)return null;
        const rect=node.getBoundingClientRect();return {x:rect.x,y:rect.y,width:rect.width,height:rect.height,
            intersects_viewport:rect.bottom>0&&rect.right>0&&rect.top<innerHeight&&rect.left<innerWidth};
    };
    const show=(record,publicEnemies)=>{
        const effect=record.effect||{}, amount=Number(effect.amount);
        const telemetry={id:record.id,engine_event_id:record.engine_event_id||null,audit_index:record.audit_index,
            action_id:record.action_id||null,kind:effect.kind,target:effect.target||null,
            amount:Number.isFinite(amount)?amount:null,captured_at:record.captured_at||null,
            scheduled_at:record.scheduled_at,rendered_at:null,acknowledged_at:null,rendered:false,
            control_id:effect.kind==='player_damage'?'game-story-shell':'game-battle',viewport:viewport()};
        history.push(telemetry);if(history.length>60)history.shift();
        let target=null,node=null;
        if(effect.kind==='player_damage'&&Number.isFinite(amount)&&amount>0){
            target=shell;pulse(shell,'combat-player-hurt',480);node=badge('−'+amount+' HP','combat-fx-incoming',layer);
        }else if(['player_hit','player_miss','player_no_damage'].includes(effect.kind)){
            const enemy=record.enemy||publicEnemies.find(row=>row.id===effect.target);
            target=targetNode(effect.target,enemy);
            if(!target){telemetry.reason='target_not_present';return;}
            if(effect.kind==='player_hit'&&Number.isFinite(amount)&&amount>0){
                pulse(target,effect.critical?'combat-enemy-critical':'combat-enemy-hit',480);
                node=badge((effect.critical?'치명타 ':'')+'−'+amount,'combat-fx-outgoing',target);
                const slash=document.createElement('span');slash.className='combat-hit-slash';target.append(slash);later(()=>slash.remove(),440);
                const impact=document.createElement('span');impact.className='combat-hit-impact';
                impact.innerHTML='<svg viewBox="0 0 40 40" aria-hidden="true"><path d="m20 2 3 12 10-7-6 11 11 2-11 3 6 10-10-6-3 11-3-11-10 6 6-10-11-3 11-2-6-11 10 7Z" fill="currentColor"/></svg>';
                target.append(impact);later(()=>impact.remove(),420);
            }else if(effect.kind==='player_miss')node=badge('빗나감','combat-fx-target-miss',target);
            else if(effect.kind==='player_no_damage')node=badge('피해 없음','combat-fx-target-miss',target);
        }
        if(!node){telemetry.reason='unsupported_effect';return;}
        telemetry.rendered_at=now();telemetry.rendered=Boolean(visibleRect(node));telemetry.target_rect=visibleRect(target);
        requestAnimationFrame(()=>requestAnimationFrame(()=>{
            if(disposed)return;telemetry.acknowledged_at=now();telemetry.effect_rect=visibleRect(node);
            telemetry.acknowledged=Boolean(telemetry.effect_rect?.intersects_viewport);
        }));
    };
    const consume=(packet,baseline=false)=>{
        if(!packet||packet.schema!==1||typeof packet.session!=='string'||!Number.isSafeInteger(packet.sequence))return;
        const nextEpoch=Number.isSafeInteger(packet.epoch)?packet.epoch:0;
        const records=Array.isArray(packet.events)?packet.events:((packet.effects||[]).map((effect,index)=>({id:packet.session+':'+nextEpoch+':'+packet.sequence+':'+index,effect})));
        if(session!==packet.session||epoch!==nextEpoch){
            clear();portraits.clear();seen.clear();history.length=0;session=packet.session;epoch=nextEpoch;sequence=packet.sequence;
            records.forEach(row=>seen.add(row.id));rememberPortraits();return;
        }
        if(baseline){records.forEach(row=>seen.add(row.id));return;}
        if(packet.sequence<sequence)return;sequence=packet.sequence;rememberPortraits();
        if(!Array.isArray(packet.events)&&!(packet.effects||[]).length){clear();return;}
        const pending=records.filter(row=>row&&typeof row.id==='string'&&!seen.has(row.id));
        pending.forEach(row=>seen.add(row.id));while(seen.size>512)seen.delete(seen.values().next().value);
        if(!pending.length)return;
        const enemies=Array.isArray(packet.enemies)?packet.enemies:[];
        pending.forEach((row,index)=>{const record={...row,scheduled_at:now()};later(()=>show(record,enemies),Math.min(index*100,1000));});
    };
    const read=(baseline=false)=>{const marker=status.querySelector('[data-combat-feedback]');if(!marker)return;
        try{consume(JSON.parse(marker.dataset.combatFeedback),baseline);}catch(_){}};
    const observer=new MutationObserver(()=>{if(!frame)frame=requestAnimationFrame(()=>{frame=0;rememberPortraits();read();});});
    read(true);rememberPortraits();observer.observe(status,{subtree:true,childList:true,attributes:true});
    const battle=document.querySelector('#game-battle');if(battle)observer.observe(battle,{subtree:true,childList:true});
    const dispose=()=>{if(disposed)return;disposed=true;observer.disconnect();if(frame)cancelAnimationFrame(frame);clear();layer.remove();portraits.clear();};
    const api={dispose,clear,diagnostics:()=>({schema:'trpg_combat_ui.v2',session,epoch,sequence,seen_count:seen.size,viewport:viewport(),history:history.map(row=>({...row}))})};
    window.__trpgCombatFeedback=api;return api;
}
