"""只读分层抽样；原文仅保存到被 Git 忽略的 analysis/。"""
import argparse
import collections
import gzip
import json
import os
import re
from pathlib import Path
import psycopg2
from dotenv import load_dotenv

RULES = {
 '课程介绍':r'课程大纲|课程介绍|课程体系|课程内容|培优|拓展',
 '学情了解':r'校内|满分|考多少|成绩|几年级|预习过|学过',
 '测评分班':r'测试|分班|测评|升班|创新班|测试链接',
 '排课选师':r'选班|选老师|上课时间|课表|周六|周日|时间段',
 '调课转班':r'调课|转班|换班|调班|换老师|时间冲突',
 '试听体验':r'试听|体验课|试课|试一下',
 '出勤提醒':r'进教室|没来上课|未上课|迟到|缺课|忘记上课',
 '请假补课回放':r'请假|补课|回放|录播|补看',
 '作业答疑':r'作业|错题|订正|不会做|解题|讲题|这道题',
 '学习反馈':r'正确率|参与度|学习情况|听懂|听不懂|专注|学习状态',
 '资料教材':r'教材|讲义|练习册|月刊|资料|电子版',
 '物流地址':r'快递|物流|取件码|收货地址|补发|漏发|邮寄',
 '账号技术':r'验证码|登不上|登录|密码|下载|摄像头|麦克风|卡顿|闪退|听不到|看不到',
 '服务交接':r'班主任|加微信|二维码|班级群|交接',
 '价格优惠':r'价格|优惠|折扣|费用|多少钱|元|块钱',
 '报名订单支付':r'报名|订单|付款|支付|拍下|购课',
 '续费存课':r'续费|续报|存课|续上',
 '退课退款':r'退费|退款|退课|不想学|不再学|不学了',
 '发票':r'发票|开票|抬头',
 '服务异议投诉':r'投诉|不满意|没人联系|没有联系|不负责|举报',
 '联系回访':r'没接|联系不到|回电话|方便吗|上班|稍后联系',
 '其他机构比较':r'其他机构|别的机构|学而思|线下|其他平台',
}

def main():
 p=argparse.ArgumentParser();p.add_argument('--env-file',required=True);a=p.parse_args()
 load_dotenv(a.env_file)
 root=Path(__file__).resolve().parents[1]/'analysis';root.mkdir(exist_ok=True)
 os.chmod(root,0o700)
 conn=psycopg2.connect(host=os.environ['DB_HOLOGRES_HOST'],port=os.getenv('DB_HOLOGRES_PORT','80'),user=os.environ['DB_HOLOGRES_USER'],password=os.environ['DB_HOLOGRES_PASSWORD'],database=os.getenv('DB_HOLOGRES_DATABASE','db'),connect_timeout=15)
 conn.set_session(readonly=True)
 sql="""WITH candidates AS (
 SELECT id,msg_type,msg_time,all_channel_text,
 row_number() OVER(PARTITION BY date_trunc('month',msg_time),msg_type ORDER BY md5(id::text)) AS rn
 FROM bi.call_to_text WHERE msg_time >= '2026-09-01' AND msg_time < '2027-01-01'
 AND transcribe_status='success' AND msg_type IN ('voice','meeting_voice_call')
 AND mod(id,7)=3
 ) SELECT id,msg_type,msg_time,all_channel_text FROM candidates WHERE rn<=12500"""
 (root/'sampling.sql').write_text(sql)
 counts=collections.Counter();hits=collections.Counter();buckets=collections.Counter();examples=collections.defaultdict(list);n=0
 pats={k:re.compile(v) for k,v in RULES.items()}
 with conn.cursor() as q, gzip.open(root/'samples_100k.jsonl.gz','wt',encoding='utf-8') as out:
  q.execute("SET statement_timeout='300s'");q.execute(sql)
  while True:
   rows=q.fetchmany(1000)
   if not rows:break
   for i,typ,dt,txt in rows:
    txt=txt or '';n+=1;counts[f'{dt:%Y-%m}:{typ}']+=1
    buckets[f'{typ}:'+('under30' if len(txt)<30 else '30-6000' if len(txt)<=6000 else 'over6000')]+=1
    out.write(json.dumps({'id':i,'msg_type':typ,'msg_time':str(dt),'text':txt},ensure_ascii=False)+'\n')
    found=False
    for label,pat in pats.items():
     m=pat.search(txt)
     if not m:continue
     found=True;hits[label]+=1
     if len(examples[label])<8:
      examples[label].append({'id':i,'type':typ,'excerpt':txt[max(0,m.start()-100):m.end()+350]})
    if not found:
     hits['无关键词命中']+=1
     if len(examples['无关键词命中'])<20:examples['无关键词命中'].append({'id':i,'type':typ,'excerpt':txt[:500]})
 conn.close()
 result={'n':n,'strata':dict(counts),'length_buckets':dict(buckets),'keyword_candidates_not_labels':dict(hits),'rules':RULES,'method':'month x message type; id mod 7 = 3 candidates; md5(id) ordering; up to 12500 per stratum; not population-weighted'}
 (root/'profile.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
 (root/'review_examples.json').write_text(json.dumps(examples,ensure_ascii=False,indent=2))
 print(json.dumps(result,ensure_ascii=False,indent=2))
 if n!=100000:raise RuntimeError(f'实际抽样 {n} 条，未达到10万，不应宣称完成')

if __name__=='__main__':main()
