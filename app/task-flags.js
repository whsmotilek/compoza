export function isUnassigned(task){return !task.assignee_id&&!(task.executors||[]).length&&!(task.contractors||[]).length;}
export function priorityRank(task){return (task.is_urgent?2:0)+(task.is_important?1:0);}
export function matchesPriority(task,filter='all'){return filter==='all'||filter==='urgent'&&!!task.is_urgent||filter==='important'&&!!task.is_important||filter==='marked'&&!!priorityRank(task);}
export function priorityLabel(task){return task.is_urgent&&task.is_important?'Срочная и важная':task.is_urgent?'Срочная':task.is_important?'Важная':'';}
export function prioritySymbols(t){return (t.is_urgent?'⏰':'')+(t.is_important?'🔥':'');}
export function priorityMarkup(task){const label=priorityLabel(task);if(!label)return '';return `<span class="task-priority ${task.is_urgent?'urgent':'important'}"><span aria-hidden="true">${prioritySymbols(task)}</span> ${label}</span>`;}
export function taskKindMarkup(t){if(t.category==='search_master')return '<span class="task-kind"><span aria-hidden="true">🔎</span> Поиск мастера</span>';if(t.category==='task')return '<span class="task-kind work"><span aria-hidden="true">🔧</span> Работа</span>';return '';}
export function taskSymbols(t){return (t.category==='search_master'?'🔎 ':t.category==='task'?'🔧 ':'')+prioritySymbols(t);}
export function assignmentLabel(task){const members=task.executors||[];const names=members.map(x=>x.name);if(task.assignee_name&&!members.some(x=>x.id===task.assignee_id))names.push(task.assignee_name);names.push(...(task.contractors||[]).map(x=>x.name+' (подрядчик)'));return names.join(', ')||'Не назначены';}
export function matchesExecutor(task,choice='all'){if(choice==='all')return true;const [kind,raw]=choice.split(':');const id=Number(raw);if(kind==='user')return task.assignee_id===id||(task.executors||[]).some(x=>x.id===id);if(kind==='contractor')return (task.contractors||[]).some(x=>x.id===id);return false;}
