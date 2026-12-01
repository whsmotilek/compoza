export function taskColorKey(t,mode='project'){return mode==='type'?t.category:mode==='status'?t.status:String(t.project_id);}
export function taskColorStyle(t,mode='project'){
 if(mode==='none')return '';
 const key=taskColorKey(t,mode);let hash=0;for(const c of key)hash=(hash*31+c.charCodeAt(0))>>>0;
 const hue=Math.round(hash*137.508%360);
 return `--task-bg:hsl(${hue} 24% 93%);--task-edge:hsl(${hue} 26% 68%);--task-ink:hsl(${hue} 18% 28%)`;
}
