import {readFileSync,mkdirSync,writeFileSync} from 'node:fs'
import {loadJSON,questions,content} from './lib/config.js'
const read=name=>readFileSync('public/'+name,'utf8')
const scripts=['rules','landing','recorder','app'].map(name=>read(name+'.js').replace(/^import .*$/gm,'').replace(/^export /gm,'')).join('\n')
const pictures=[null,...[1,2,3,4,5].map(i=>'data:image/png;base64,'+readFileSync('public/stage'+i+'.png').toString('base64'))]
const data=JSON.stringify({questions,content,docs:loadJSON('public/documents.json')}).replaceAll('<','\\u003c')
const demo=`globalThis.PICTURES=${JSON.stringify(pictures)};
globalThis.DEMO={data:${data},call(action,b){
 const self=this;
 if(action==='state')return {mode:'demo',price:890000,open:true,leads:true,order:self.order,author:'Автор практики'}
 if(action==='begin')self.order={id:'demo',revision:0,price:890000,status:'draft',d:initial(),clips:[]}
 if(action==='lead')return {ok:true}
 if(action==='forget'){this.order=null;this.clips={};return {}}
 const r=self.order
 self.clips??={}
 if(action==='audio')return self.clips[b.field]
 if(action==='save'||action==='voice'){
   if(r.d.choice.route?.[0]!==b.d.choice.route?.[0]){
     for(const k of ['route_other','skill','episode','response','episode_add','response_add','barrier'])delete self.clips[k]
   }
   r.d=b.d;r.revision++
   if(action==='voice')self.clips[b.field]=b.clip
   const ids=schema(this.data.questions,r.d,Object.keys(self.clips)).map(x=>x.id)
   for(const k of Object.keys(self.clips))if(!ids.includes(k)||!self.clips[k])delete self.clips[k]
   r.clips=Object.keys(self.clips)
 }
 if(action==='checkout')r.status='pending'
 if(action==='simulate')r.status=b.result
 return JSON.parse(JSON.stringify(r))
}};`
const js=demo+'\n'+scripts
new Function(js)
const html=read('index.html').replace('<link rel="stylesheet" href="/style.css">',()=>'<style>'+read('style.css')+'</style>').replace('<script type="module" src="/app.js"></script>',()=>'<script>\n"use strict";\n'+js+'\n</script>')
mkdirSync('dist',{recursive:true})
writeFileSync('dist/Persona-demo.html',html)
