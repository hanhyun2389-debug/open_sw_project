"""Offline reader for the nine-column 교양/전공/졸업학점 summary layout."""
import io
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile


def _recognize(path):
    shell = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    if not shell.is_file():
        raise ValueError('Windows 로컬 OCR을 사용할 수 없습니다. OpenAI 인식 또는 직접 입력을 사용하세요.')
    try:
        result = subprocess.run([str(shell), '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File',
                                 str(Path(__file__).with_name('windows_ocr.ps1')), '-ImagePath', str(path.resolve())],
                                capture_output=True, encoding='utf-8', timeout=40,
                                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if result.returncode:
            raise ValueError('Windows 문자 인식에 실패했습니다. 한국어 OCR 언어 팩과 파일 접근 권한을 확인하세요.')
        return json.loads(result.stdout)
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
        raise ValueError('Windows 문자 인식을 실행하지 못했습니다.') from None


def extract_local(raw):
    import numpy as np
    from PIL import Image, UnidentifiedImageError
    if not raw or len(raw)>10*1024*1024:
        raise ValueError('10MB 이하의 스크린샷을 사용하세요.')
    try:
        with Image.open(io.BytesIO(raw)) as source:
            if source.width*source.height>20000000:
                raise ValueError('2천만 화소 이하의 이미지를 사용하세요.')
            image=source.convert('RGB')
    except (UnidentifiedImageError,OSError,Image.DecompressionBombError):
        raise ValueError('이미지 파일을 읽지 못했습니다.') from None
    pixels=np.array(image).astype(float)
    dark=pixels.max(2)<100
    positions=np.flatnonzero(dark.mean(0)>.25)
    clusters=[]
    for x in positions:
        if not clusters or x>clusters[-1][-1]+1:
            clusters.append([int(x)])
        else:
            clusters[-1].append(int(x))
    borders=[int(np.median(c)) for c in clusters]
    grid=None
    for i in range(len(borders)-9):
        selected=borders[i:i+10]
        gaps=np.diff(selected)
        if gaps.min()>20 and gaps.max()/gaps.min()<1.18:
            grid=selected;break
    if grid is None:
        raise ValueError('로컬 OCR은 교양 4열·전공 4열·졸업학점 1열 형식의 표를 지원합니다. 다른 표는 OpenAI 인식이나 직접 입력을 사용하세요.')
    with tempfile.TemporaryDirectory(prefix='graduation-ocr-') as tmp:
        original=Path(tmp)/'original.png'; image.save(original)
        original_result=_recognize(original)
        words=original_result['words']
        labels={}
        for word in words:
            if word['x']>=grid[0]:continue
            text=word['text']
            y=word['y']+word['height']/2
            if '조건' in text:labels['required']=y
            elif '학점' in text and not any(c in text for c in ('필','묘','요')):labels['completed']=y
            elif ('포' in text or '합' in text) and ('신' in text or '청' in text):labels['including']=y
        if set(labels)!= {'required','completed','including'} or not labels['required']<labels['completed']<labels['including']:
            raise ValueError('이수조건·이수학점·수강신청 포함 행을 구분하지 못했습니다. 표 전체를 선명하게 캡처하거나 OpenAI 인식을 사용하세요.')
        row_height=min(labels['completed']-labels['required'],labels['including']-labels['completed'])
        left,right=grid[0]+2,grid[-1]-2
        top=max(0,int(labels['required']-row_height*.46))
        bottom=min(image.height,int(labels['including']+row_height*.46))
        r,g,b=pixels[:,:,0],pixels[:,:,1],pixels[:,:,2]
        colored=((b>80)&(b>r*1.4)&(b>g*1.2))|((r>100)&(r>g*1.4)&(r>b*1.2))
        mask=Image.fromarray(np.where(colored,0,255).astype('uint8')).convert('RGB')
        cropped=mask.crop((left,top,right,bottom))
        scale=min(3.5,2500/cropped.width)
        enlarged=cropped.resize((round(cropped.width*scale),round(cropped.height*scale)))
        path=Path(tmp)/'numbers.png';enlarged.save(path)
        numeric=_recognize(path)['words']
        table={key:[None]*9 for key in labels}
        for word in numeric:
            if not re.fullmatch(r'\d+(?:\.\d+)?',word['text']):continue
            x=left+(word['x']+word['width']/2)/scale
            y=top+(word['y']+word['height']/2)/scale
            row=min(labels,key=lambda key:abs(labels[key]-y))
            if abs(labels[row]-y)>row_height*.4:continue
            for col in range(9):
                if grid[col]<x<grid[col+1]:
                    if table[row][col] is not None:
                        raise ValueError('동일 학점 셀에 여러 숫자가 인식되었습니다. 직접 확인이 필요합니다.')
                    table[row][col]=float(word['text'])
        # Korean Windows OCR can omit thin consecutive digit 1 glyphs. Read only
        # unambiguous, separated narrow ink runs; never derive values from sums.
        for row,y in labels.items():
            for col,value in enumerate(table[row]):
                if value is not None:continue
                ink=colored[max(0,int(y-row_height*.4)):int(y+row_height*.4),grid[col]+3:grid[col+1]-3]
                runs=[]
                for x in np.flatnonzero(ink.any(0)):
                    if not runs or x>runs[-1][-1]+1:runs.append([int(x)])
                    else:runs[-1].append(int(x))
                if 1<=len(runs)<=3 and all(ink[:,run].any(1).sum()>=8 and len(run)/ink[:,run].any(1).sum()<=.28 for run in runs):
                    table[row][col]=float('1'*len(runs))
        warnings=['로컬 OCR 결과입니다. 원본과 숫자를 비교해주세요. 세로로 가는 숫자 1은 픽셀 형태로 보완 인식합니다.']
        for key,values in table.items():
            for col,value in enumerate(values):
                if value is None:warnings.append(f'{key} 행 {col+1}번째 학점 확인 필요')
            for indexes,total_col in [([0,1,2],3),([4,5,6],7)]:
                if values[total_col] is not None and all(values[c] is not None for c in indexes):
                    if abs(sum(values[c] for c in indexes)-values[total_col])>.01:
                        warnings.append(f'{key} 행 부분 합계 불일치: 숫자를 확인해주세요.')
        names=['교양 공통','교양 영역','교양 선택','전공 기초','전공 필수','전공 선택']
        columns=[0,1,2,4,5,6]
        result=dict(required=table['required'][8],completed=table['completed'][8],including=table['including'][8],warnings=warnings,
                    rows=[{'구분':name,'요구 학점':table['required'][col],'이수 완료':table['completed'][col],'수강신청 포함':table['including'][col]} for name,col in zip(names,columns)])
        from screenshot_import import validate_extraction
        return validate_extraction(result)
