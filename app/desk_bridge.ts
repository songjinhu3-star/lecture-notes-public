import fs from 'node:fs/promises';
import path from 'node:path';
import {randomUUID} from 'node:crypto';

const str = {type:'string'};
const integer = {type:'integer'};
const basic = {url:str, query:str, number:integer, page:integer, start:integer, end:integer, file:str, previous:{type:'boolean'}};
const schemas = {
  web_panel: {op:{type:'string',enum:['state','open_app','visit','back','forward','reload']},id:str,url:str},
  spawn_subagents: {jobs:{type:'array',minItems:1,maxItems:4,items:{type:'object',properties:{role:str,task:str},required:['role','task']}}},
  merge_csv: {...basic, first_id:integer, second_id:integer, date_column:str, amount_column:str},
  classroom: {
    op:{type:'string', enum:['courses','connect','list','save','wait_file','create','status','read','wait','cancel']},
    course:str, file:str, job:str, page:integer, attachment:integer, saved_attachment:integer,
    kind:str, instruction:str, count:integer, mode:str, source_mode:str, summary_pages:integer,
    ranges:{type:'array',items:{type:'object',properties:{file_id:str,start:integer,end:integer},required:['file_id','start','end']}},
  },
  job_pages: {op:{type:'string',enum:['list','read']},page:integer},
  bot_memory: {op:{type:'string',enum:['list','set','remove']},key:str,value:str},
  delegate_team: {...(process.env.ROOST_REVIEW_ENABLED==='0'?{}:{reviewer:str}), jobs:{type:'array',maxItems:4,items:{type:'object',properties:{member:str,task:str},required:['member','task']}}},
  delegate_bot: {member:str, task:str},
  create_personal_bot: {name:str, guide:str},
  install_space_app: {name:str, html:str},
  work_history: {before:integer},
  work_checkpoint: {note:str},
  open_terminal: {},
};

export function register(pi, tools) {
  const dir = process.env.LECTURE_TOOL_CHANNEL;
  if (!dir) return;
  for (const [name, description] of Object.entries(tools)) {
    pi.registerTool({
      name, label:name, description,
      parameters:{type:'object', properties:schemas[name] ?? basic, ...(name==='classroom'?{required:['op']}:{})},
      async execute(_, args, signal) {
        const base = path.join(dir, randomUUID());
        await fs.writeFile(base+'.tmp', JSON.stringify({name,args}));
        await fs.rename(base+'.tmp', base+'.req');
        const waiting = ['delegate_bot','delegate_team','spawn_subagents'].includes(name) || name==='classroom' && ['wait','wait_file'].includes(args.op);
        const deadline = waiting ? Infinity : Date.now()+180000;
        while (!signal?.aborted && Date.now()<deadline) {
          try {
            const result = JSON.parse(await fs.readFile(base+'.res','utf8'));
            if (result.error) throw Error(result.error);
            return {content:result.content,details:{}};
          } catch (error) {
            if (error.code!=='ENOENT') throw error;
          }
          await new Promise(resolve => setTimeout(resolve, waiting ? 400 : 100));
        }
        throw Error('도구 작업이 중단됐어요.');
      },
    });
  }
}
