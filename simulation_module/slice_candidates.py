"""Observed vertical interfaces for off-centre, reflective or plugged Via sections."""


def horizontal_support(image,lines,normal_bounds=None):
    from slice_vision import vision_modules
    cv,np=vision_modules();h,w=image.shape[:2];lab=cv.cvtColor(image,cv.COLOR_BGR2LAB).astype('float32')
    supported=0
    for x,a,_,b in lines:
        x=int(x);votes=[]
        for edge in (a,b):
            y=int(edge)
            if y<3 or y>=h-3:continue
            if normal_bounds and min(abs(y-bound) for bound in normal_bounds)<2:continue
            choices=range(max(2,y-5),min(h-2,y+6))
            yy=max(choices,key=lambda yy:float(np.linalg.norm(lab[yy+2,x]-lab[yy-2,x])))
            dy=float(np.linalg.norm(lab[yy+2,x]-lab[yy-2,x]));dx=float(np.linalg.norm(lab[yy,max(0,x-2)]-lab[yy,min(w-1,x+2)]))
            votes.append(dy>=8 and dy>=dx*.7)
        if votes and all(votes):supported+=1
    return supported/max(1,len(lines))


def via_lines(image,mask,bounds):
    from slice_vision import vision_modules,runs
    cv,np=vision_modules();h,w=mask.shape;x0,y0,x1,y1=bounds
    lab=cv.GaussianBlur(cv.cvtColor(image,cv.COLOR_BGR2LAB).astype('float32'),(7,1),0)
    blue=(image[:,:,0]>120)&(image[:,:,0]>image[:,:,2].astype(float)*1.5)
    red=(image[:,:,2]>150)&(image[:,:,1]<100)&(image[:,:,0]<100)
    hidden=cv.dilate((blue|red).astype('uint8'),np.ones((5,5),np.uint8))>0
    left_hist=np.zeros(w);right_hist=np.zeros(w);samples=[]
    for y in range(y0,y1,max(1,h//100)):
        delta=lab[y,8:]-lab[y,:-8];contrast=np.linalg.norm(delta,axis=1)
        positive=(delta[:,0]>10)&(contrast>18)&((delta[:,1]>2)|(delta[:,2]>4))
        negative=(delta[:,0]<-10)&(contrast>18)&((delta[:,1]<-2)|(delta[:,2]<-4))
        valid=~hidden[y,4:w-4];positive&=valid;negative&=valid
        positive[:max(0,x0-4)]=False;positive[max(0,x1-4):]=False
        negative[:max(0,x0-4)]=False;negative[max(0,x1-4):]=False
        aa=[a+4+int(np.argmax(contrast[a:b])) for a,b in runs(positive)]
        bb=[a+4+int(np.argmax(contrast[a:b])) for a,b in runs(negative)]
        for x in aa:left_hist[x]+=1
        for x in bb:right_hist[x]+=1
        samples.append((y,aa,bb))
    radius=max(9,(w//40)|1)
    def peaks(hist):
        score=cv.GaussianBlur(hist.reshape(1,-1),(radius,1),0).ravel()
        found=[]
        for _ in range(6):
            x=int(np.argmax(score))
            if score[x]<=0:break
            found.append((x,float(score[x])));score[max(0,x-radius):x+radius+1]=0
        return found
    pairs=[(la+ra,l,r) for l,la in peaks(left_hist) for r,ra in peaks(right_hist) if r-l>w*.06]
    if not pairs:return None
    _,left,right=max(pairs)
    lines=[[],[]];diameter=[]
    for y,aa,bb in samples:
        edges=[]
        for side,outer,choices in ((0,left,aa),(1,right,bb)):
            close=[x for x in choices if abs(x-outer)<w*.04]
            if not close:edges.append(None);continue
            edge=min(close,key=lambda x:abs(x-outer));direction=1 if side==0 else -1
            candidates=[]
            seed_x=[edge+direction*d for d in range(4,12) if x0<=edge+direction*d<x1]
            copper=np.median(lab[y,seed_x],axis=0)
            for distance in range(8,max(9,int(w*.075))):
                inner=edge+direction*distance
                if not x0+5<inner<x1-5 or hidden[y,inner-4:inner+5].any():continue
                before=np.mean(lab[y,inner-5:inner-1],axis=0);after=np.mean(lab[y,inner+1:inner+5],axis=0)
                delta=(before-after)*direction;contrast=float(np.linalg.norm(delta))
                if contrast<15 or not (delta[0]>10 or delta[1]>3 or delta[2]>5):continue
                inside,outside=(before,after) if side==0 else (after,before)
                change=float(np.linalg.norm(inside[1:]-outside[1:]))
                if change<6 or np.linalg.norm(outside[1:]-copper[1:])<np.linalg.norm(inside[1:]-copper[1:])+3:continue
                candidates.append((change-distance*.15,inner))
            if not candidates:edges.append(None);continue
            inner=max(candidates)[1];a,b=sorted((edge,inner))
            # Interface contrast alone is not copper evidence (e.g. resin/void boundary).
            if mask[y,a:b].mean()<.25:edges.append(None);continue
            lines[side].append([a,y,b,y]);edges.append(inner)
        if len(edges)==2 and all(e is not None for e in edges) and edges[1]>edges[0]:diameter.append([edges[0],y,edges[1],y])
    return lines+[diameter] if min(map(len,lines))>=8 else None
