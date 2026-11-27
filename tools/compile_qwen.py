"""Compile a Qwen 2.1 pose-conditioned ComfyUI API graph from a shot list."""
import argparse
from copy import deepcopy
import json
from pathlib import Path, PurePosixPath
import re

TEMPLATE = Path(__file__).resolve().parents[1] / 'workflows/qwen21_angle_base_api.json'

POSES = {
    'front': '平视正面，面部朝向镜头，两眼均清楚可见',
    'left': '四分之三侧脸，鼻尖指向画面左侧，双眼都可见，远侧脸颊较窄',
    'right': '四分之三侧脸，鼻尖指向画面右侧，双眼都可见，远侧脸颊较窄',
    'left_profile': '大角度左侧脸，鼻尖指向画面左侧，近侧眼清楚，远侧眼仅少量可见',
    'right_profile': '大角度右侧脸，鼻尖指向画面右侧，近侧眼清楚，远侧眼仅少量可见',
}
FRAMES = {
    'head_shoulders': '完整头顶到双肩下缘，衣领可见',
    'chest': '完整头顶到上胸，双肩和上衣可见',
    'waist': '完整头顶到髋骨上缘，画面底部露出腰线和裤腰',
}


def prompt_for(shot):
    pose = shot.get('pose') or POSES[shot['angle']]
    if shot['framing'] == 'waist':
        return ('拉远相机拍摄一张腰部以上人像。从完整头顶取景到髋骨上缘，画面下沿清楚露出腰线和裤腰。'
                f'保留 <image1> 的面部身份，<image2> 核对五官，<image3> 核对发际线。{pose}。'
                f'{shot["expression"]}，穿{shot["clothing"]}。{shot["lighting"]}。'
                '自然肤质，免冠，无可见配饰，单人单幅。')
    framing = FRAMES.get(shot['framing'], shot['framing'])
    return ('<image1>,<image2>,<image3> 是同一位女性在不同拍摄场景下的身份参考。'
            '保持同一人物的脸型、五官比例、自然肤色和发际线。'
            f'拍摄全新单幅人像。{pose}；{shot["expression"]}；穿{shot["clothing"]}；'
            f'{framing}，头顶与下巴完整入镜。{shot["lighting"]}。'
            '面部清晰，肤质自然，保留原有皮肤特征。免冠，头发自然，无眼镜、耳环、项链、发夹或其他配饰。单人，构图独立，无字。')


def compile_graph(spec):
    template=json.loads(TEMPLATE.read_text(encoding='utf-8'))
    kinds={node['class_type']:key for key,node in template.items()}
    for field, node_type, input_name in (('unet', 'UNETLoader', 'unet_name'),
                                          ('encoder', 'CLIPLoader', 'clip_name'),
                                          ('vae', 'VAELoader', 'vae_name')):
        if field in spec.get('models', {}):
            template[kinds[node_type]]['inputs'][input_name] = spec['models'][field]
    variant_ids=[kinds[kind] for kind in ('TextEncodeQwenImage21','KSampler','VAEDecode','SaveImage')]
    graph={key:node for key,node in template.items() if key not in variant_ids}
    images={}
    shot_ids=set()
    for i,shot in enumerate(spec['shots']):
        shot_id=shot['id']
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]*',shot_id) or shot_id in shot_ids:
            raise ValueError(f'invalid or duplicate shot id {shot_id!r}')
        shot_ids.add(shot_id)
        refs=spec['ref_groups'][shot['refs']]
        posewear=shot.get('posewear')
        if len(refs)>4 or len(set(refs))!=len(refs):
            raise ValueError(f'{shot_id}: supply up to four distinct references')
        if posewear is not None and (len(refs) not in (2, 3) or not shot.get('prompt')):
            raise ValueError(f'{shot_id}: PoseWear requires two identity images, an optional body reference, and an explicit prompt')
        if len(refs)!=3 and not shot.get('prompt'):
            raise ValueError(f'{shot_id}: set an explicit prompt when using a reference count other than three')
        ref_nodes=[]
        for path in refs:
            if '\\' in path or PurePosixPath(path).is_absolute() or '..' in PurePosixPath(path).parts:
                raise ValueError(f'{shot_id}: use ComfyUI input-relative POSIX paths')
            key=images.setdefault(path,str(3000+len(images)))
            graph.setdefault(key,{'class_type':'LoadImage','inputs':{'image':path}})
            ref_nodes.append(key)
        if posewear is not None:
            options={'pose':posewear['pose'], 'view':posewear.get('view','auto'),
                     'source_mode':posewear.get('source_mode','offline')}
            key=images.setdefault(tuple(options.values()),str(3000+len(images)))
            graph.setdefault(key,{'class_type':'PoseWearReference','inputs':options})
            ref_nodes.append(key)
        prefix=spec.get('output_prefix','character_multiview/portrait')
        if not re.fullmatch(r'[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*',prefix):
            raise ValueError('output_prefix must be an output-relative prefix')
        remap={key:str(20000+4*i+j) for j,key in enumerate(variant_ids)}
        for key in variant_ids:
            node=deepcopy(template[key]); args=node['inputs']; kind=node['class_type']
            for name,val in args.items():
                if isinstance(val,list) and val[0] in remap:
                    args[name]=[remap[val[0]],val[1]]
            if kind=='TextEncodeQwenImage21':
                args['prompt']=shot['prompt'] if 'prompt' in shot else prompt_for(shot)
                args.update({f'images.image_{j}':[node_id,0] for j,node_id in enumerate(ref_nodes,1)})
            elif kind=='KSampler':args['seed']=int(shot['seed'])
            elif kind=='SaveImage':args['filename_prefix']=f'{prefix}_{shot_id}'
            graph[remap[key]]=node
    if not shot_ids:
        raise ValueError('at least one shot is required')
    return graph


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--spec',required=True,type=Path)
    parser.add_argument('--out',required=True,type=Path)
    args=parser.parse_args()
    spec=json.loads(args.spec.read_text(encoding='utf-8'))
    graph=compile_graph(spec)
    args.out.write_text(json.dumps(graph,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(f'{len(spec["shots"])} output branches -> {args.out}')

if __name__=='__main__':main()
