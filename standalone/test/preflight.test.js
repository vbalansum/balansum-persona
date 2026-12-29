import test from 'node:test'
import assert from 'node:assert/strict'
import {shopCredentials,checkShop} from '../lib/preflight.js'
const fake={shop:'42',secret:'live_simulated_for_tests'}
test('старые имена переменных и чтение только двух полей Lockbox',()=>{
  assert.deepEqual(shopCredentials({PRODUCTION_SHOP_ID:fake.shop,PRODUCTION_SECRET_KEY:fake.secret}),fake)
  const seen=[]
  const values=shopCredentials({},(cmd,args)=>{
    assert.equal(cmd,'yc')
    assert.deepEqual(args.slice(0,6),['lockbox','payload','get','--name','balansum-yookassa-production','--key'])
    seen.push(args.at(-1))
    return seen.length===1?fake.shop:fake.secret
  })
  assert.deepEqual(seen,['PRODUCTION_SHOP_ID','PRODUCTION_SECRET_KEY'])
  assert.deepEqual(values,fake)
  assert.throws(()=>shopCredentials({SHOP_ID:fake.shop}))
  assert.throws(()=>shopCredentials({},()=>{throw Error('failure')}),/Lockbox/)
})
test('проверка магазина выполняет только GET, отклоняет несовместимый магазин и фискализацию',async()=>{
  const info={account_id:fake.shop,status:'enabled',test:false,payment_methods:['sbp']}
  const send=body=>async(url,options)=>{
    assert.equal(url,'https://api.yookassa.ru/v3/me')
    assert.equal(options.method,'GET')
    assert.ok(!options.body)
    assert.equal(options.redirect,'error')
    return Response.json(body)
  }
  assert.deepEqual(await checkShop(fake,send(info)),{ready:true,sbp:true})
  for(const change of [{test:true},{account_id:'404'},{status:'disabled'},{payment_methods:[]},{fiscalization:{enabled:true}},{fiscalization_enabled:true}])
    await assert.rejects(checkShop(fake,send({...info,...change})))
  await assert.rejects(checkShop(fake,async()=>Response.json({},{status:401})))
})
