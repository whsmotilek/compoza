export function taskColorKey(t,mode='project'){return mode==='type'?t.category:mode==='status'?t.status:String(t.project_id);}
export function taskColorStyle(t,mode='project'){
 if(mode==='none')return '';
 const key=taskColorKey(t,mode);let hash=0;for(const c of key)hash=(hash*31+c.charCodeAt(0))>>>0;
 const id=Number(key);
 const hue=Math.round((mode==='project'&&Number.isSafeInteger(id)?id:hash)*137.508%360);
 return `--task-bg:hsl(${hue} 38% 92%);--task-edge:hsl(${hue} 34% 59%);--task-ink:hsl(${hue} 26% 26%)`;
}
