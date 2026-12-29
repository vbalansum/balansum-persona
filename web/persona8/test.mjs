import {saveBrief} from './brief.mjs'
import assert from 'node:assert/strict'
import {execFileSync} from 'node:child_process'
const consent={adult:true,privacy:true,personal:true,offer:true,audio:true,version:'offer-20261228;privacy-20261228-v2;consent-20261228'}
const clips={episode:{type:'audio/webm',seconds:2,data:'YQ=='}}
let corrupt=false, count=0
async function request(action,b){
  switch(action){
    case 'v2_legal_accept':case 'v2_audio_consent':return {consent_saved:true,legal_version:consent.version}
    case 'v2_start':return {}
    case 'v2_audio_upload':return {audio_id:'test'}
    case 'v2_audio_read':return {audio_id:'test',mime_type:'audio/webm',audio_base64:corrupt?'':clips.episode.data}
    case 'v2_save':
      assert(!('hidden' in b.fields))
      execFileSync('python',['-c',`import json,sys,rules_v2 as r
b=json.load(sys.stdin)
assert r.phone(b['phone'])
assert r.contact(b['contact_method'],b['contact_details'],b['phone'])
assert r.review(b['choices'],b['fields'],audio_consent=True,ready_audio={'episode':'test'})['ready']`],{cwd:'backend',input:JSON.stringify(b)})
      count++
      return {saved:true}
    default:throw Error(action)
  }
}
for(let n=0;n<6;n++){
  const d={name:'Test',phone:'+79991234567',method:'telegram',contact:'@example',choice:{route:[n],comfort:[0]},text:{response:'ok',skill:'ok',route_other:'ok',hidden:'skip'}}
  const ids=['route','comfort','episode','response',...(n===2?['skill']:n===5?['route_other']:[])]
  corrupt=false
  await saveBrief(request,d,clips,consent,ids)
  await saveBrief(request,{...d,text:{...d.text,episode:'text'}},{},consent,ids)
  await assert.rejects(saveBrief(request,d,clips,{...consent,audio:false},ids),/Consent/)
  corrupt=true
  await assert.rejects(saveBrief(request,d,clips,consent,ids),/verification/)
}
assert.equal(count,12)
