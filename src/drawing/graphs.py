"""Small, deterministic ComfyUI API graph builders. No user-supplied workflows."""

from .catalog import CHECKPOINTS, filenames

STYLES = {
    '自然': '',
    '摄影': 'cinematic photo, natural light',
    '插画': 'editorial illustration, soft textured colors',
    '水彩': 'watercolor painting, fine brushwork',
}
RATIOS = {'1:1': (512, 512), '3:4': (480, 640), '4:3': (640, 480), '16:9': (768, 448)}
PRESETS = {
    'sd15': (20, 7.0, 'euler', 'normal'),
    'sdxl': (24, 6.0, 'euler', 'normal'),
    'turbo': (4, 1.0, 'euler_ancestral', 'normal'),
    'zimage': (8, 1.0, 'res_multistep', 'simple'),
    'moss': (25, 2.5, 'er_sde', 'simple'),
    'moss_base': (30, 3.0, 'er_sde', 'simple'),
    'minimax': (6, 1.0, 'euler', 'simple'),
    'klein': (4, 1.0, 'euler', 'simple'),
    'qwen': (8, 1.0, 'euler', 'simple'),
}


def accepts_negative(card):
    # CFG=1 skips unconditional conditioning, except Qwen which encodes both strings.
    return PRESETS[card['graph']][1] > 1 or card['graph'] == 'qwen'


def build(
    card,
    prompt,
    seed,
    ratio='1:1',
    style='自然',
    image=None,
    strength=0.65,
    negative='',
    steps=None,
    checkpoint=None,
    style_lora=None,
    small=False,
):
    if not accepts_negative(card):
        negative = ''
    if not prompt.strip() or len(prompt) > 3000 or len(negative) > 1000:
        raise ValueError('描述需为 1–3000 字，反向词最多 1000 字。')
    arch = card['graph']
    if image and arch not in CHECKPOINTS:
        raise ValueError('此方案只支持文本生成')
    if not 0 <= seed < 2**63 or not 0.1 <= strength <= 1:
        raise ValueError('生成参数超出范围')
    n, cfg, sampler, schedule = PRESETS[arch]
    if steps is not None:
        if not 1 <= steps <= 60:
            raise ValueError('步数需在 1 到 60 之间')
        if arch != 'qwen':
            n = steps
    text = ', '.join(filter(None, (prompt.strip(), STYLES[style])))
    width, height = RATIOS[ratio]
    if arch not in ('sd15', 'turbo'):
        width *= 2
        height *= 2
    if small:
        width,height=(max(320,round(v*0.75/64)*64) for v in (width,height))
    names = [name for _, name in filenames(card)]
    graph = {}

    def node(key, kind, **args):
        graph[key] = {'class_type': kind, 'inputs': args}
        return [key, 0]

    latent_type = 'EmptyLatentImage'
    if arch in CHECKPOINTS:
        model = node('1', 'CheckpointLoaderSimple', ckpt_name=checkpoint or names[0])
        clip, vae = ['1', 1], ['1', 2]
    else:
        model = node('1', 'UNETLoader', unet_name=names[0], weight_dtype='default')
        kind = {'zimage': 'lumina2', 'klein': 'flux2', 'qwen': 'qwen_image', 'minimax': 'minimax'}.get(
            arch, 'moss_image'
        )
        clip = node('2', 'CLIPLoader', clip_name=names[1], type=kind, device='default')
        vae = node('3', 'VAELoader', vae_name=names[2])
        if arch in ('moss', 'moss_base', 'klein'):
            latent_type = 'EmptyFlux2LatentImage'
        if arch == 'zimage':
            model = node('11', 'ModelSamplingAuraFlow', model=model, shift=3.0)
            latent_type = 'EmptySD3LatentImage'
    if style_lora:
        from .local_workflow import relative
        entry,item,weight=style_lora
        if (checkpoint or arch not in ('sdxl','moss') or entry.group!='风格 LoRA'
                or arch not in entry.family or entry.key!=item.path or not item.path.startswith('loras/')
                or weight not in (0.4,0.7,1.0)):
            raise ValueError('请重新选择当前模型支持的风格。')
        model=node('18','LoraLoaderModelOnly',model=model,
                   lora_name=relative(item).split('/',1)[1],strength_model=weight)
    if arch == 'minimax':
        pos = node(
            '4',
            'MiniMaxH3ImageConditioning',
            clip=clip,
            vae=vae,
            prompt=text,
            width=width,
            height=height,
        )
        latent = ['4', 1]
        neg = node('5', 'ConditioningZeroOut', conditioning=pos)
    else:
        if arch == 'qwen':
            pos = node(
                '4',
                'TextEncodeQwenImage21',
                clip=clip,
                prompt=text,
                negative_prompt=negative,
                resolution=1024,
            )
            neg = ['4', 1]
        else:
            pos = node('4', 'CLIPTextEncode', clip=clip, text=text)
            neg = node('5', 'CLIPTextEncode', clip=clip, text=negative)
        if image:
            raw = node('12', 'LoadImage', image=image)
            scaled = node(
                '13',
                'ImageScale',
                image=raw,
                upscale_method='lanczos',
                width=width,
                height=height,
                crop='center',
            )
            latent = node('6', 'VAEEncode', pixels=scaled, vae=vae)
        else:
            latent = node('6', latent_type, width=width, height=height, batch_size=1)
    if arch in ('qwen', 'klein'):
        sigmas = (
            node('14', 'Flux2Scheduler', steps=n, width=width, height=height)
            if arch == 'klein'
            else node(
                '14',
                'ManualSigmas',
                sigmas='1.0, 0.978453, 0.95418, 0.926626, 0.89508, 0.845148, 0.704534, 0.414568, 0',
            )
        )
        guide = node('15', 'CFGGuider', model=model, positive=pos, negative=neg, cfg=cfg)
        result = node(
            '7',
            'SamplerCustomAdvanced',
            noise=node('16', 'RandomNoise', noise_seed=seed),
            guider=guide,
            sampler=node('17', 'KSamplerSelect', sampler_name=sampler),
            sigmas=sigmas,
            latent_image=latent,
        )
    else:
        result = node(
            '7',
            'KSampler',
            model=model,
            positive=pos,
            negative=neg,
            latent_image=latent,
            seed=seed,
            steps=n,
            cfg=cfg,
            sampler_name=sampler,
            scheduler=schedule,
            denoise=strength if image else 1.0,
        )
    decoded = node('8', 'VAEDecode', samples=result, vae=vae)
    node('9', 'PreviewImage', images=decoded)
    return graph
