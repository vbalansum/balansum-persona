// Pass the gateway's authenticated request function. Never create a payment here.
export async function saveBrief(request, d, clips, consent, visibleIds) {
  const version='offer-20261228;privacy-20261228-v2;consent-20261228'
  const visible=new Set(visibleIds)
  const entries=Object.entries(clips).filter(([k,c])=>visible.has(k)&&c)
  if (consent.version!==version || !['adult','privacy','personal','offer'].every(k=>consent[k]===true)
      || (entries.length && consent.audio!==true)) throw Error('Consent required')
  const fields=Object.create(null)
  for(const [k,text] of Object.entries(d.text)) if(visible.has(k)&&text.trim()) fields[k]={text}
  const choices=Object.fromEntries(Object.entries(d.choice).filter(([k])=>visible.has(k)))
  const accepted=await request('v2_legal_accept',{adult:true,personal_data:true,legal_version:version})
  if(!accepted.consent_saved||accepted.legal_version!==version) throw Error('Consent not saved')
  await request('v2_start',{confirm:'live-order'})
  if(entries.length){
    const audio=await request('v2_audio_consent',{personal_data:true,audio:true,consent_version:'live-v2',legal_version:version})
    if(!audio.consent_saved) throw Error('Audio consent not saved')
  }
  for(const [field,c] of entries){
    const mime_type=c.type.split(';')[0].toLowerCase()
    const duration_seconds=Math.ceil(c.seconds)
    if(!['audio/webm','audio/ogg','audio/mp4','audio/wav'].includes(mime_type)||!(duration_seconds>=1&&duration_seconds<=180)||!c.data) throw Error('Invalid recording')
    const {audio_id}=await request('v2_audio_upload',{field,mime_type,duration_seconds,audio_base64:c.data})
    const read=await request('v2_audio_read',{field})
    if(!audio_id||read.audio_id!==audio_id||read.audio_base64!==c.data||read.mime_type!==mime_type) throw Error('Audio verification failed')
    fields[field]={text:fields[field]?.text||'',audio_id}
  }
  const result=await request('v2_save',{confirm:true,personal_data:true,consent_version:'live-v2',
    client_name:d.name,phone:d.phone,contact_method:d.method,contact_details:d.contact,choices,fields})
  if(result.saved!==true) throw Error('Brief not saved')
  return result
}
