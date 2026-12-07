const $=s=>document.querySelector(s), token=localStorage.getItem('agendasaude_token');
const esc=s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;').replaceAll("'",'&#39;');

let rows=[], doctors=[], weekDirty=false, currentDoctor='';
const statuses=['AGENDADA','CONFIRMADA','REALIZADA','CANCELADA'];

async function api(path,body){
    const r=await fetch(path,{
        method:body?'POST':'GET',
        headers:{
            Authorization:`Bearer ${token}`,
            'Content-Type':'application/json'
        },
        ...(body?{body:JSON.stringify(body)}:{})
    });

    if(r.status===401&&path!=='/api/logout'){
        weekDirty=false;
        localStorage.removeItem('agendasaude_token');
        location.href='/';
        throw Error('Sua sessão expirou. Entre novamente.');
    }

    const d=await r.json();
    if(!r.ok)throw Error(d.error);
    return d;
}

// Evita envio duplicado enquanto a requisição está em andamento.
async function busy(b,task){
    if(b.disabled)return;
    b.disabled=true;
    b.setAttribute('aria-busy','true');

    try{
        await task();
    }finally{
        b.disabled=false;
        b.removeAttribute('aria-busy');
    }
}

// Aviso flutuante; erros de carregamento ficam fixos.
function msg(s,type='success',persist=false){
    const el=$('#message');
    el.textContent=s;
    el.className=`toast show${type==='error'?' error':''}`;
    clearTimeout(msg.timer);

    if(!persist){
        msg.timer=setTimeout(()=>{
            el.className='toast';
        },4000);
    }
}

// Data local de hoje (AAAA-MM-DD).
const todayIso=()=>new Date(Date.now()-new Date().getTimezoneOffset()*60000).toISOString().slice(0,10);

// Próximas consultas primeiro; depois as anteriores.
function sortForTable(list){
    const t=todayIso();
    const k=r=>r.appointment_date+' '+r.appointment_time;

    const next=list
        .filter(r=>r.appointment_date>=t)
        .sort((a,b)=>k(a).localeCompare(k(b)));

    const past=list
        .filter(r=>r.appointment_date<t)
        .sort((a,b)=>k(b).localeCompare(k(a)));

    return {next,past};
}

function render(){
    renderCharts(rows,doctors);

    const filtered=chartFilter(rows,doctors)
        .filter(r=>!$('#filter').value||r.status===$('#filter').value);

    const {next,past}=sortForTable(filtered);

    const row=r=>`<tr>
        <td>${esc(r.appointment_date)} ${esc(r.appointment_time)}</td>
        <td>${esc(r.patient)}</td>
        <td>${esc(r.doctor)}</td>
        <td>${esc(r.status)}</td>
        <td>${(
            r.status==='AGENDADA'
                ?['CONFIRMADA','REALIZADA','CANCELADA']
                :r.status==='CONFIRMADA'
                    ?['REALIZADA','CANCELADA']
                    :[]
        ).map(s=>`<button class="small-button" data-id="${r.id}" data-status="${s}">${s}</button>`).join('')}</td>
    </tr>`;

    const group=(title,list)=>list.length
        ?`<tr class="table-group"><th colspan="5">${title} (${list.length})</th></tr>`+list.map(row).join('')
        :'';

    $('#appointments').innerHTML=
        '<table><thead><tr><th>Data / hora</th><th>Paciente</th><th>Profissional</th><th>Status</th><th>Ações</th></tr></thead><tbody>'+
        group('Próximas consultas',next)+
        group('Consultas anteriores',past)+
        '</tbody></table>'+
        (!filtered.length?'<p>Nenhuma consulta encontrada.</p>':'');
}

async function refresh(){
    const d=await api('/api/manage/overview');

    rows=d.appointments;
    doctors=d.doctors;

    $('#title').textContent=d.role==='admin'
        ?'Painel administrativo'
        :'Painel profissional';

    // Atendimentos e prontuários são exclusivos dos profissionais.
    $('#careLink').hidden=d.role!=='professional';

    render();
}

async function loadWeek(){
    const id=$('#doctor').value;
    if(!id)return;

    const d=await api('/api/manage/availability?doctor_id='+id);
    if($('#doctor').value!==id)return;

    const times=['08:00','09:00','10:00','11:00','13:00','14:00','15:00','16:00'];
    const days=['Seg','Ter','Qua','Qui','Sex','Sáb','Dom'];

    weekDirty=false;
    currentDoctor=id;

    $('#week').innerHTML=
        '<table><thead><tr><th>Hora</th>'+
        days.map(x=>`<th>${x}</th>`).join('')+
        '</tr></thead><tbody>'+
        times.map(t=>`<tr><th>${t}</th>${
            days.map((day,w)=>`<td>
                <input type="checkbox"
                    aria-label="${day} ${t}"
                    data-day="${w}"
                    data-time="${t}"
                    ${d.slots.some(x=>x.weekday===w&&x.time===t)?'checked':''}>
            </td>`).join('')
        }</tr>`).join('')+
        '</tbody></table>';
}

$('#filter').onchange=render;

$('#week').onchange=()=>{
    weekDirty=true;
};

$('#doctor').onchange=()=>{
    if(weekDirty&&!confirm('Há alterações de disponibilidade não salvas. Descartar e trocar de profissional?')){
        $('#doctor').value=currentDoctor;
        return;
    }

    loadWeek().catch(e=>msg(e.message,'error'));
};

$('#appointments').onclick=async e=>{
    const b=e.target.closest('button[data-id]');

    if(!b||b.disabled||!confirm('Alterar situação da consulta?'))return;

    await busy(b,async()=>{
        try{
            await api('/api/manage/status',{
                id:Number(b.dataset.id),
                status:b.dataset.status
            });

            await refresh();
            msg('Consulta atualizada.');
        }catch(e){
            msg(e.message,'error');
        }
    });
};

$('#availability').onsubmit=e=>{
    e.preventDefault();

    return busy($('#availability button'),async()=>{
        try{
            if(!currentDoctor||$('#doctor').value!==currentDoctor){
                throw Error('Aguarde o carregamento da disponibilidade.');
            }

            await api('/api/manage/availability',{
                doctor_id:Number(currentDoctor),
                slots:[...$('#week').querySelectorAll('input:checked')]
                    .map(x=>({
                        weekday:Number(x.dataset.day),
                        time:x.dataset.time
                    }))
            });

            weekDirty=false;
            msg('Disponibilidade salva.');
        }catch(e){
            msg(e.message,'error');
        }
    });
};

$('#logout').onclick=async()=>{
    if(weekDirty&&!confirm('Há alterações de disponibilidade não salvas. Sair mesmo assim?'))return;

    weekDirty=false;

    try{
        await api('/api/logout',{});
    }finally{
        localStorage.removeItem('agendasaude_token');
        location.href='/';
    }
};

(async()=>{
    try{
        await refresh();

        $('#doctor').innerHTML=doctors.map(d=>
            `<option value="${d.id}">${esc(d.name)} — ${esc(d.specialty)}</option>`
        ).join('');

        setupCharts(doctors);
        render();
        await loadWeek();
    }catch(e){
        msg(e.message,'error',true);
    }
})();

// Avisa antes de fechar ou recarregar a página com alterações não salvas.
window.addEventListener('beforeunload',e=>{
    if(weekDirty){
        e.preventDefault();
        e.returnValue='';
    }
});