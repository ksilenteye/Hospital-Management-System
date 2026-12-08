"""Leakage-aware ResNet50 vs EfficientNetV2-L comparison for the 5-class Kaggle set.

Run in Colab/Kaggle with a GPU. Keeps the dataset's supplied test split untouched.
Exact duplicate copies crossing into test are quarantined from train/validation.
This cannot detect all near-duplicates or patient-level overlap.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import shutil
import time
from pathlib import Path

import numpy as np
import pandas as pd
import torch
from PIL import Image, ImageFile
from sklearn.metrics import (accuracy_score, classification_report,
                             confusion_matrix, f1_score, precision_score,
                             recall_score)
from torch import nn
from torch.utils.data import DataLoader
from torchvision import datasets, transforms
from torchvision.models import ResNet50_Weights, resnet50

ImageFile.LOAD_TRUNCATED_IMAGES = False
CLASSES = ["Bacterial Pneumonia", "Corona Virus Disease", "Normal", "Tuberculosis", "Viral Pneumonia"]
EXTS = {".jpg", ".jpeg", ".png", ".bmp"}
SEED = 42


def seed_all(seed=SEED):
    random.seed(seed); np.random.seed(seed); torch.manual_seed(seed)
    if torch.cuda.is_available(): torch.cuda.manual_seed_all(seed)


def find_root(root: Path) -> Path:
    candidates=[root]
    candidates.extend(p.parent for p in root.rglob("train") if p.is_dir())
    for candidate in candidates:
        if (candidate / "train").is_dir() and (candidate / "test").is_dir():
            return candidate
    raise FileNotFoundError(f"Could not find train/val/test folders below {root}")


def files_in(root: Path, split: str):
    base = root / split
    if not base.is_dir(): raise FileNotFoundError(f"Missing split: {base}")
    rows=[]
    for cls in sorted(p for p in base.iterdir() if p.is_dir()):
        if cls.name not in CLASSES: print(f"WARNING: unexpected class folder: {cls.name}")
        for p in cls.rglob("*"):
            if p.is_file() and p.suffix.lower() in EXTS: rows.append((p, cls.name))
    return rows


def sha256(path: Path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""): h.update(chunk)
    return h.hexdigest()


def audit_and_quarantine(root: Path, out: Path):
    rows=[]; bad=[]
    for split in ["train","val","test"]:
        for path,label in files_in(root,split):
            try:
                with Image.open(path) as im: im.verify()
                rows.append({"split":split,"class":label,"path":str(path),"sha256":sha256(path)})
            except Exception as e: bad.append({"split":split,"class":label,"path":str(path),"error":str(e)})
    df=pd.DataFrame(rows)
    if df.empty: raise ValueError("No readable image files found")
    counts=df.groupby(["split","class"]).size().unstack(fill_value=0)
    print("Readable image distribution:\n",counts)
    print("Corrupt images:",len(bad))
    dup=df[df.duplicated("sha256",keep=False)].sort_values("sha256")
    dup.to_csv(out/"exact_duplicates.csv",index=False)
    pd.DataFrame(bad).to_csv(out/"corrupt_images.csv",index=False)
    test_hashes=set(df.loc[df.split.eq("test"),"sha256"])
    quarantine=set(df.loc[df.split.isin(["train","val"]) & df.sha256.isin(test_hashes),"sha256"])
    print("Exact hashes crossing into test (train/val copies will be excluded):",len(quarantine))
    clean=df[~(df.split.isin(["train","val"]) & df.sha256.isin(quarantine))].copy()
    clean.to_csv(out/"audited_manifest.csv",index=False)
    if len(clean[clean.split.eq("test")])==0: raise ValueError("Test split is empty")
    return clean, counts


class ManifestDataset(torch.utils.data.Dataset):
    def __init__(self, frame, class_to_idx, transform):
        self.rows=list(zip(frame.path,frame['class'])); self.class_to_idx=class_to_idx; self.transform=transform
    def __len__(self): return len(self.rows)
    def __getitem__(self,i):
        path,label=self.rows[i]
        with Image.open(path) as im: image=im.convert("RGB")
        return self.transform(image),self.class_to_idx[label]


def make_loaders(manifest, size, batch, workers):
    mean,std=(.49495694,)*3,(.24466455,)*3
    train_tf=transforms.Compose([transforms.Resize((size,size)),transforms.RandomHorizontalFlip(),transforms.RandomRotation(5),transforms.ToTensor(),transforms.Normalize(mean,std)])
    eval_tf=transforms.Compose([transforms.Resize((size,size)),transforms.ToTensor(),transforms.Normalize(mean,std)])
    mapping={c:i for i,c in enumerate(CLASSES)}
    result={}
    for split in ["train","val","test"]:
        part=manifest[manifest.split.eq(split)]
        if part.empty: raise ValueError(f"No usable {split} images after audit")
        ds=ManifestDataset(part,mapping,train_tf if split=="train" else eval_tf)
        result[split]=DataLoader(ds,batch_size=batch,shuffle=(split=="train"),num_workers=workers,pin_memory=torch.cuda.is_available())
    return result


def make_model(name, nclasses):
    if name=="resnet50":
        model=resnet50(weights=ResNet50_Weights.IMAGENET1K_V2)
        model.fc=nn.Linear(model.fc.in_features,nclasses)
        return model
    try: import timm
    except ImportError as e: raise RuntimeError("Install timm to run EfficientNetV2-L: pip install timm") from e
    return timm.create_model("tf_efficientnetv2_l.in21k_ft_in1k",pretrained=True,num_classes=nclasses)


def train_eval(name, loaders, out, epochs, device):
    model=make_model(name,len(CLASSES)).to(device)
    optimizer=torch.optim.AdamW(model.parameters(),lr=1e-4,weight_decay=1e-4)
    loss_fn=nn.CrossEntropyLoss(label_smoothing=.05)
    scaler=torch.amp.GradScaler("cuda",enabled=device.type=="cuda")
    best=-1; best_path=out/f"{name}_best.pt"; history=[]
    for epoch in range(epochs):
        model.train(); losses=[]
        for x,y in loaders['train']:
            x,y=x.to(device),y.to(device);optimizer.zero_grad(set_to_none=True)
            with torch.autocast(device_type=device.type,enabled=device.type=="cuda"):
                logits=model(x);loss=loss_fn(logits,y)
            scaler.scale(loss).backward();scaler.step(optimizer);scaler.update();losses.append(loss.item())
        model.eval(); truth=[];pred=[]
        with torch.no_grad():
            for x,y in loaders['val']:
                with torch.autocast(device_type=device.type,enabled=device.type=="cuda"): z=model(x.to(device))
                truth.extend(y.numpy());pred.extend(z.argmax(1).cpu().numpy())
        score=f1_score(truth,pred,average="macro")
        history.append({"epoch":epoch+1,"train_loss":float(np.mean(losses)),"val_macro_f1":float(score)})
        print(f"{name} epoch {epoch+1}/{epochs}: train_loss={np.mean(losses):.4f}, val_macro_f1={score:.4f}")
        if score>best:
            best=score;torch.save({"model":model.state_dict(),"classes":CLASSES,"name":name,"epoch":epoch+1},best_path)
        if device.type=="cuda": torch.cuda.empty_cache()
    pd.DataFrame(history).to_csv(out/f"{name}_history.csv",index=False)
    checkpoint=torch.load(best_path,map_location=device,weights_only=False);model.load_state_dict(checkpoint['model']);model.eval()
    truth=[];pred=[]
    with torch.no_grad():
        for x,y in loaders['test']:
            with torch.autocast(device_type=device.type,enabled=device.type=="cuda"): z=model(x.to(device))
            truth.extend(y.numpy());pred.extend(z.argmax(1).cpu().numpy())
    result={"model":name,"best_epoch_by_validation_macro_f1":checkpoint['epoch'],"n_test":len(truth),"accuracy":accuracy_score(truth,pred),"macro_f1":f1_score(truth,pred,average='macro'),"weighted_f1":f1_score(truth,pred,average='weighted'),"macro_precision":precision_score(truth,pred,average='macro',zero_division=0),"macro_recall":recall_score(truth,pred,average='macro',zero_division=0),"classification_report":classification_report(truth,pred,labels=list(range(len(CLASSES))),target_names=CLASSES,output_dict=True,zero_division=0),"confusion_matrix":confusion_matrix(truth,pred,labels=list(range(len(CLASSES)))).tolist()}
    return result


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--data',type=Path,required=True,help='Dataset root containing train/val/test class folders')
    ap.add_argument('--out',type=Path,default=Path('lung_comparison_results'))
    ap.add_argument('--models',nargs='+',choices=['resnet50','efficientnetv2_l'],default=['resnet50','efficientnetv2_l'])
    ap.add_argument('--epochs',type=int,default=12);ap.add_argument('--batch-size',type=int,default=16);ap.add_argument('--workers',type=int,default=2);ap.add_argument('--size',type=int,default=320);ap.add_argument('--seed',type=int,default=SEED)
    args=ap.parse_args();seed_all(args.seed);args.out.mkdir(parents=True,exist_ok=True)
    root=find_root(args.data.resolve());print('Dataset root:',root)
    manifest,_=audit_and_quarantine(root,args.out)
    loaders=make_loaders(manifest,args.size,args.batch_size,args.workers)
    device=torch.device('cuda' if torch.cuda.is_available() else 'cpu');print('Device:',device)
    results=[]
    for model_name in args.models:
        start=time.time();r=train_eval(model_name,loaders,args.out,args.epochs,device);r['seconds']=round(time.time()-start,1);results.append(r)
        (args.out/f'{model_name}_test_metrics.json').write_text(json.dumps(r,indent=2),encoding='utf-8')
    summary=pd.DataFrame([{k:r[k] for k in ['model','best_epoch_by_validation_macro_f1','n_test','accuracy','macro_f1','weighted_f1','macro_precision','macro_recall','seconds']} for r in results])
    summary.to_csv(args.out/'comparison_summary.csv',index=False);print('\nTEST RESULTS (test used once after validation-based checkpoint selection):\n',summary.to_string(index=False))
    print('\nCaution: exact-hash audit cannot identify every transformed duplicate or patient overlap. This is a research benchmark, not clinical validation.')

if __name__=='__main__': main()
