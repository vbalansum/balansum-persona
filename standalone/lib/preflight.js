import {execFileSync} from 'node:child_process'

export function shopCredentials(env,read=execFileSync){
  const shop=env.SHOP_ID||env.PRODUCTION_SHOP_ID
  const secret=env.SHOP_SECRET||env.PRODUCTION_SECRET_KEY
  if(shop&&secret)return {shop,secret}
  if(shop||secret)throw Error('Заполнена только часть реквизитов ЮKassa. Укажите оба или оставьте оба пустыми для Lockbox.')
  const get=key=>{
    try{
      return read('yc',['lockbox','payload','get','--name','balansum-yookassa-production',
        ...(env.YC_FOLDER_ID?['--folder-id',env.YC_FOLDER_ID]:[]),'--key',key],
        {stdio:['ignore','pipe','pipe'],encoding:'utf8',timeout:15000,maxBuffer:8192}).trim()
    }catch{throw Error('Нет доступа к секрету ЮKassa. Проверьте профиль yc, каталог и право чтения Lockbox.')}
  }
  return {shop:get('PRODUCTION_SHOP_ID'),secret:get('PRODUCTION_SECRET_KEY')}
}

export async function checkShop({shop,secret},send=fetch){
  if(!/^\d{1,20}$/.test(shop)||shop==='1578675'||!/^live_\S{16,}$/.test(secret))throw Error('Нужны реквизиты действующего магазина.')
  let info
  try{
    const response=await send('https://api.yookassa.ru/v3/me',{
      method:'GET',redirect:'error',signal:AbortSignal.timeout(12000),
      headers:{Authorization:'Basic '+Buffer.from(shop+':'+secret).toString('base64'),Accept:'application/json'}
    })
    if(!response.ok)throw Error()
    info=await response.json()
  }catch{throw Error('Не удалось подтвердить настройки ЮKassa. Проверьте доступ к API и учётные данные.')}
  if(info.account_id!==shop||info.test!==false||info.status!=='enabled'||!Array.isArray(info.payment_methods)||!info.payment_methods.length)
    throw Error('Магазин не прошёл проверку статуса, идентификатора или доступных способов оплаты.')
  if(info.fiscalization?.enabled===true||info.fiscalization_enabled===true)
    throw Error('Магазин требует проверки фискализации. Этот проект рассчитан на ручные чеки НПД. Сверьте настройки с владельцем.')
  return {ready:true,sbp:info.payment_methods.includes('sbp')}
}
