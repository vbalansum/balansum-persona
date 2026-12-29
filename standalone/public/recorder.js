export function playback(audio,clip){
  const bytes=Uint8Array.from(atob(clip.data),c=>c.charCodeAt(0))
  audio.src=URL.createObjectURL(new Blob([bytes],{type:clip.type}))
  audio.hidden=false
}
export function release(root) {
  for(const el of root.querySelectorAll('audio')) {
    el.pause()
    if(el.src.startsWith('blob:')) URL.revokeObjectURL(el.src)
  }
}
export function recorder(dialog,save){
  let rec,stream,timer,clip,active=true
  const stop=()=>{
    clearInterval(timer)
    if(rec?.state==='recording')rec.stop()
    stream?.getTracks().forEach(t=>t.stop())
  }
  dialog.innerHTML=`<h2 id="modalTitle">Голосовой ответ</h2>
  <p>До 3 минут и 1,5 МБ. Перед сохранением можно прослушать запись.</p>
  <label class="opt"><input type="checkbox">Даю согласие на запись и обработку голосового ответа.</label>
  <p role="status"></p><audio controls hidden></audio><div class="bar"><button id="record" disabled>Записать</button>
  <button id="stop" hidden>Остановить</button><button id="keep" hidden>Сохранить</button><button class="quiet" id="cancel">Отмена</button></div>`
  const el=s=>dialog.querySelector(s),start=el('#record'),finish=el('#stop'),keep=el('#keep'),output=el('p[role]'),ok=el('input')
  const note=t=>{output.textContent=t}
  const fail=msg=>{stop(); start.disabled=false; finish.hidden=true; note(msg)}
  dialog.onclose=()=>{active=false;stop();release(dialog);dialog.onclose=null}
  el('#cancel').onclick=()=>dialog.close()
  ok.onchange=()=>{start.disabled=!ok.checked;keep.disabled=!ok.checked}
  finish.onclick=stop
  start.onclick=async()=>{
    if(!ok.checked)return
    start.disabled=true;keep.hidden=true;ok.disabled=true;release(dialog);el('audio').hidden=true
    note('Разрешите доступ к микрофону.')
    try{
      const type=['audio/webm;codecs=opus','audio/ogg;codecs=opus','audio/mp4','audio/webm'].find(t=>MediaRecorder.isTypeSupported(t))
      stream=await navigator.mediaDevices.getUserMedia({audio:true})
      if(!active||!dialog.open){stop();return}
      rec=new MediaRecorder(stream,{...(type?{mimeType:type}:{}),audioBitsPerSecond:48000})
      const parts=[],begin=performance.now()
      let error=false
      rec.ondataavailable=e=>{if(e.data.size)parts.push(e.data)}
      rec.onerror=()=>{error=true;fail('Запись прервалась. Повторите или ответьте текстом.')}
      rec.onstop=()=>{
        stop()
        if(error||!active)return
        const mime=(rec.mimeType||parts[0]?.type||'').split(';')[0]
        const blob=new Blob(parts,{type:mime})
        if(!['audio/webm','audio/mp4','audio/ogg'].includes(mime)||!blob.size||blob.size>1500000)
          return fail('Не удалось прочитать запись. Попробуйте более короткий ответ или текст.')
        const seconds=Math.min(180,Math.max(1,Math.ceil((performance.now()-begin)/1000)))
        const reader=new FileReader()
        reader.onerror=()=>fail('Не удалось прочитать запись.')
        reader.onload=()=>{
          if(!active)return
          clip={type:mime,seconds,data:reader.result.split(',')[1]}
          playback(el('audio'),clip)
          finish.hidden=true;keep.hidden=false;start.disabled=false;start.textContent='Перезаписать'
          note('Прослушайте запись перед сохранением.')
        }
        reader.readAsDataURL(blob)
      }
      rec.start();finish.hidden=false
      timer=setInterval(()=>{
        const seconds=Math.floor((performance.now()-begin)/1000)
        note('Запись · '+seconds+' с')
        if(seconds>=180)stop()
      },250)
    }catch{fail('Микрофон недоступен. Проверьте разрешение в браузере или ответьте текстом.')}
  }
  keep.onclick=async()=>{
    if(!ok.checked||!clip)return
    keep.disabled=true;start.disabled=true
    try {await save(clip);dialog.close()}catch(e){note(e.message);keep.disabled=false;start.disabled=false}
  }
  dialog.showModal()
}
