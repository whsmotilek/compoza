const UPSTREAM=new URL('https://compoza.95-163-227-180.sslip.io');
export function targetFor(input){const url=new URL(input);if(!['/app','/api','/demo'].some(p=>url.pathname===p||url.pathname.startsWith(p+'/')))return null;url.protocol=UPSTREAM.protocol;url.hostname=UPSTREAM.hostname;url.port='';url.username='';url.password='';return url;}
export default {async fetch(request,env={}){
 if(env.ENABLE_PROXY!=="true")return new Response("Используйте основной адрес Kompoza.",{status:503,headers:{"Content-Type":"text/plain; charset=utf-8","Cache-Control":"no-store"}});
 const incoming=new URL(request.url);
 if(incoming.pathname==='/')return Response.redirect(incoming.origin+'/app/',302);
 const target=targetFor(request.url);if(!target)return new Response('Not found',{status:404});
 if(!['GET','HEAD','POST','PATCH','OPTIONS'].includes(request.method))return new Response('Method not allowed',{status:405});
 if(Number(request.headers.get('content-length')||0)>2_000_000)return new Response('Upload too large',{status:413});
 const headers=new Headers(request.headers);for(const h of ['host','x-forwarded-host','x-forwarded-proto','x-forwarded-for'])headers.delete(h);
 try{
  const upstream=await fetch(new Request(target.toString(),{method:request.method,headers,body:['GET','HEAD'].includes(request.method)?undefined:request.body,duplex:'half',redirect:'manual',cache:'no-store'}),{cache:'no-store'});
  const resultHeaders=new Headers(upstream.headers);resultHeaders.set('Cache-Control','private, no-store');resultHeaders.set('X-Content-Type-Options','nosniff');resultHeaders.set('Referrer-Policy','no-referrer');
  const location=resultHeaders.get('location');if(location){const next=new URL(location,UPSTREAM);if(next.origin===UPSTREAM.origin)resultHeaders.set('location',incoming.origin+next.pathname+next.search+next.hash);}
  return new Response(upstream.body,{status:upstream.status,statusText:upstream.statusText,headers:resultHeaders});
 }catch{return new Response('Система временно недоступна. Повторите попытку.',{status:502,headers:{'Content-Type':'text/plain; charset=utf-8','Cache-Control':'no-store'}});}
}};
