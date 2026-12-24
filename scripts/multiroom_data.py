"""六房间评测标注，独立声明预期设备与预设，不调用待评测的解析器。"""
import csv
import json
import random
from pathlib import Path

DATA = Path(__file__).resolve().parents[1]/"data"
ROOMS = {
    "living":("客厅","light ac curtain tv lamp speaker purifier vacuum humidifier"),
    "master":("主卧","light lamp ac curtain humidifier"),
    "guest":("次卧","light ac curtain"),
    "study":("书房","light lamp ac purifier"),
    "kitchen":("厨房","light fan"),
    "bath":("卫生间","light fan")
}
NAMES={"light":"主灯","ac":"空调","curtain":"窗帘","tv":"电视","lamp":"落地灯","speaker":"音箱",
       "purifier":"净化器","vacuum":"扫地机","humidifier":"加湿器","fan":"排风扇"}
DEFAULT={"light":80,"ac":26,"curtain":100,"tv":1,"lamp":45,"speaker":30,
         "purifier":1,"vacuum":1,"humidifier":50,"fan":1}
TITLES={"master_lamp":"床头灯","study_lamp":"台灯","kitchen_light":"照明灯","bath_light":"照明灯"}
ITEMS={}
for room,(name,types) in ROOMS.items():
    for kind in types.split():
        key=kind if room=="living" else room+"_"+kind
        ITEMS[key]=(room,kind,name+TITLES.get(key,NAMES[kind]),DEFAULT[kind])
LIVING=list(ITEMS)[:9]
GOLD={
    "home":dict(zip(LIVING,[80,26,100,0,45,0,1,0,0])),
    "movie":dict(zip(LIVING,[0,25,0,1,15,35,1,0,0])),
    "away":{**dict.fromkeys(ITEMS,0),"vacuum":1},
    "sleep":{**dict.fromkeys(LIVING,0),"master_light":0,"master_lamp":10,"master_curtain":0,"master_ac":26,"master_humidifier":50},
    "morning":{**dict(zip(LIVING,[55,0,100,0,0,20,1,0,0])),"master_light":50,"master_lamp":0,"master_curtain":100,"master_humidifier":0},
    "read":{"study_light":65,"study_lamp":100,"study_ac":26,"study_purifier":1}
}


def generate():
    rows={}
    def add(group,text,actions=None,query=None,scene="",room="living",reject=False):
        values={**GOLD.get(scene,{}),**(actions or {})}
        for frame in ("{}","帮我{}","小栖，{}"):
            phrase=frame.format(text)
            entry=[group,phrase,scene,json.dumps(values),",".join(query or []),int(reject),room]
            assert phrase not in rows or rows[phrase]==entry,phrase
            rows[phrase]=entry

    for k,(r,t,name,on) in ITEMS.items():
        for template in ("打开{}","开启{}","把{}打开","{}开一下","启动{}"):
            add("switch",template.format(name),{k:on})
        for template in ("关闭{}","关掉{}","把{}关掉","{}关一下","停止{}"):
            add("switch",template.format(name),{k:0})
        for template in ("查询{}状态","{}开着吗","查看{}","{}现在怎么样"):
            add("query",template.format(name),query=[k])
        if on!=1:
            vals={"ac":[16,19,22,25,28,30],"humidifier":[30,35,40,55,60,70]}.get(t,[5,20,35,50,75,100])
            for i,v in enumerate(vals):
                add("value",("把"+name+"调到" if i%2 else name+"设为")+str(v)+("度" if t=="ac" else "%"),{k:v})
        others=[x for x in ITEMS if ITEMS[x][0]!=r]
        for j in range(4):
            other=others[(list(ITEMS).index(k)+j*3)%len(others)]
            other_name=ITEMS[other][2]
            add("compound","打开"+name+"，关闭"+other_name,{k:on,other:0})
            add("compound","关掉"+name+"然后开启"+other_name,{k:0,other:ITEMS[other][3]})
    for r,(name,_) in ROOMS.items():
        add("scope",f"关闭除{name}以外的所有灯",{k:0 for k,(a,b,_,_) in ITEMS.items() if a!=r and b in ("light","lamp")})
        add("scope",f"查询{name}所有设备状态",query=[k for k,v in ITEMS.items() if v[0]==r])
        add("scope",f"关闭{name}所有设备",{k:0 for k,v in ITEMS.items() if v[0]==r})
        add("context",f"灯调到{31+list(ROOMS).index(r)}%",{("light" if r=="living" else r+"_light"):31+list(ROOMS).index(r)},room=r)
    add("scope","打开全屋的空调",{k:26 for k,v in ITEMS.items() if v[1]=="ac"})
    add("scope","查询所有设备状态",query=list(ITEMS))
    add("scope","关闭所有灯",{k:0 for k,v in ITEMS.items() if v[1] in ("light","lamp")})
    for text,actions in [("打开卧室的灯，关闭客厅的电视",{"master_light":80,"tv":0}),
                         ("把客厅空调调到26度，卧室调到24度",{"ac":26,"master_ac":24}),
                         ("打开厨房和卫生间的排风扇",{"kitchen_fan":1,"bath_fan":1}),
                         ("主卧和次卧的灯都打开",{"master_light":80,"guest_light":80}),
                         ("把次卧和书房的空调分别调到22度和25度",{"guest_ac":22,"study_ac":25})]:
        add("compound",text,actions)
    for scene,phrases in {
        "home":"回家模式 我回来了 我到家了 切换回家模式",
        "away":"离家模式 我出门了 我要去上班 切换离家模式",
        "movie":"观影模式 我想看电影 开启影院模式 切换观影模式",
        "morning":"晨起模式 我起床了 早上好 切换晨起模式",
        "sleep":"睡眠模式 我要睡觉了 晚安 切换睡眠模式",
        "read":"阅读模式 我想看书 开始读书 切换阅读模式",
    }.items():
        for text in phrases.split():
            add("scene",text,scene=scene)
    for r in ("客厅","主卧","次卧","书房"):
        key={"客厅":"","主卧":"master_","次卧":"guest_","书房":"study_"}[r]
        add("indirect",r+"有点热",{key+"ac":24})
        add("indirect",r+"太暗了",{key+"light":80})
    for text in ("关闭厨房的空调","打开书房电视","打开阳台灯","不要关闭主卧灯","关闭卧室的灯，厨房空调调到25度",
                 "打开客厅电视，主卧空调调到45度","卫生间排风扇调到30%","打开和关闭厨房灯","关闭厨房灯，打开厨房灯",
                 "主卧加湿器设为80%","把次卧空调设为15度","明早打开主卧窗帘","过五分钟关闭浴室排风扇",
                 "打开书房灯然后关闭餐厅灯","打开主卧落地灯","推荐一部电影","开灯，查询厨房排风扇状态",
                 "如果天黑就打开次卧主灯","主卧窗帘开到110%","开书房灯，打开次卧净化器"):
        add("guard",text,reject=True)
    records=list(rows.values())
    random.Random(42).shuffle(records)
    with (DATA/"rooms.csv").open("w",encoding="utf-8-sig",newline="") as f:
        out=csv.writer(f)
        out.writerow(["id","group","text","scene","actions","query","reject","room"])
        out.writerows([[f"R{i:04d}",*r] for i,r in enumerate(records,1)])
    print(len(records),"multi-room commands")


if __name__=="__main__":
    generate()
