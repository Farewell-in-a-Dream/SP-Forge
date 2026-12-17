// The panel keeps only the active front and back textures. No external asset
// references are added to the animation blueprint or the main widget's imports.
namespace Palette {
using Pin=UEdGraphPin*;
void Label(FPanelGraph& G,Pin In,const FSPControl& C,Pin Text,int Y){
    auto* Set=G.Call(UTextBlock::StaticClass(),TEXT("SetText"),20,Y,G.Get(C.Status,19,Y+1));
    if(Text)G.Link(Text,Set->FindPinChecked(TEXT("InText")));else G.DefaultText(Set,TEXT("InText"),TEXT("ERR"));
    G.Run(In,Set);
}
void Install(UWidgetBlueprint* BP){
    if(!SPSettings().HasColors())return;
    FEdGraphPinType Num;Num.PinCategory=UEdGraphSchema_K2::PC_Int;
    for(const auto& B:SPSettings().Bindings)if(B.Palette()){
        AddVariable(BP,B.Cached,UTexture2D::StaticClass());
        if(B.SplitBase())AddVariable(BP,B.BackCached,UTexture2D::StaticClass());
    }
    for(const auto& C:SPSettings().Controls)if(C.Palette())
        FBlueprintEditorUtils::AddMemberVariable(BP,C.Loaded,Num,TEXT("0"));
    FBlueprintEditorUtils::MarkBlueprintAsStructurallyModified(BP);
    for(const auto& C:SPSettings().Controls)if(C.Palette()){
        auto* Entry=SPFunction(BP,C.Pick);FPanelGraph G(Entry->GetGraph());
        auto* Choice=G.Get(C.Hidden,0,1);auto* Current=G.Get(C.Loaded,0,2);
        auto* Changed=G.Branch(Entry->FindPinChecked(UEdGraphSchema_K2::PN_Then),G.Math(TEXT("NotEqual_IntInt"),Choice,1,1,Current),2,0);
        auto* Control=G.Call(UKismetMathLibrary::StaticClass(),TEXT("Clamp"),2,2);
        G.Link(Choice,Control->FindPinChecked(TEXT("Value")));G.Default(Control,TEXT("Min"),TEXT("0"));
        G.Default(Control,TEXT("Max"),*FString::FromInt(C.Images.Num()-1));
        Pin Go=G.Set(Changed->GetThenPin(),C.Hidden,3,0,Control->GetReturnValuePin());
        Pin Text=nullptr;
        for(int32 I=1;I<C.Images.Num();++I){
            auto* Is=G.Math(TEXT("EqualEqual_IntInt"),Choice,3,I+2,nullptr,*FString::FromInt(I));
            auto* T=G.Call(UKismetMathLibrary::StaticClass(),TEXT("SelectText"),16,I+2);
            G.DefaultText(T,TEXT("A"),*C.Badge(I));G.Link(Is,T->FindPinChecked(TEXT("bPickA")));
            if(Text)G.Link(Text,T->FindPinChecked(TEXT("B")));else G.DefaultText(T,TEXT("B"),*C.Badge(0));
            Text=T->GetReturnValuePin();
        }
        // Load all distinct images into function-local pins. If any fails,
        // restore the shared index before publishing any member's new cache.
        TArray<TPair<FName,Pin>> Pending;
        int Y=0;
        auto Resolve=[&](const TArray<FString>& Images,FName Destination){
            Pin Path=nullptr;
            auto Full=[](const FString& P){return P+TEXT(".")+FPackageName::GetShortName(P);};
            for(int32 I=1;I<Images.Num();++I){
                auto* Is=G.Math(TEXT("EqualEqual_IntInt"),Choice,4,Y+I+1,nullptr,*FString::FromInt(I));
                auto* S=G.Call(UKismetMathLibrary::StaticClass(),TEXT("SelectString"),5,Y+I+1);
                G.Default(S,TEXT("A"),*Full(Images[I]));G.Link(Is,S->FindPinChecked(TEXT("bPickA")));
                if(Path)G.Link(Path,S->FindPinChecked(TEXT("B")));else G.Default(S,TEXT("B"),*Full(Images[0]));
                Path=S->GetReturnValuePin();
            }
            auto* Make=G.Call(UKismetSystemLibrary::StaticClass(),TEXT("MakeSoftObjectPath"),7,Y+1);
            G.Link(Path,Make->FindPinChecked(TEXT("PathString")));
            auto* Soft=G.Call(UKismetSystemLibrary::StaticClass(),TEXT("Conv_SoftObjPathToSoftObjRef"),8,Y+1);
            G.Link(Make->GetReturnValuePin(),Soft->FindPinChecked(TEXT("SoftObjectPath")));
            auto* Load=G.Call(UKismetSystemLibrary::StaticClass(),TEXT("LoadAsset_Blocking"),9,Y);
            G.Link(Soft->GetReturnValuePin(),Load->FindPinChecked(TEXT("Asset")));
            auto* Cast=G.AsMesh(G.Run(Go,Load),Load->GetReturnValuePin(),10,Y,UTexture2D::StaticClass());
            auto* Undo=G.Set(Cast->GetInvalidCastPin(),C.Hidden,11,Y-3,Current);
            Label(G,Undo,C,nullptr,Y-3);
            Go=Cast->GetValidCastPin();Pending.Emplace(Destination,Cast->GetCastResultPin());
            Y+=Images.Num()+5;
        };
        for(int32 Id:C.Members){
            const auto& B=SPSettings().Bindings[Id];
            Resolve(B.Images,B.Cached);
            if(B.SplitBase()){
                auto Back=B.Images;Back[0]=B.BackImage;Resolve(Back,B.BackCached);
            }
        }
        int X=13;
        for(auto& Pair:Pending)Go=G.Set(Go,Pair.Key,X++,Y,Pair.Value);
        Go=G.Set(Go,C.Loaded,X++,Y,Choice);
        Go=G.Set(Go,TEXT("SPRefresh"),X,Y,nullptr,TEXT("true"));
        Label(G,Go,C,Text,Y);
    }
    FBlueprintEditorUtils::MarkBlueprintAsStructurallyModified(BP);
}
void Apply(FPanelGraph& G,Pin In,Pin Mesh,const FSPControl& C,int Slot,int Y){
    // CreateDynamicMaterialInstance on a component reuses an existing MID when
    // SourceMaterial is unset. Never replace it with a stock placeholder asset.
    auto* Tex=G.Get(C.Cached,20,Y+1);
    Pin Valid=G.Valid(Tex,21,Y+1);
    if(C.SplitBase())Valid=G.Math(TEXT("BooleanAND"),Valid,21,Y+3,G.Valid(G.Get(C.BackCached,20,Y+2),21,Y+2));
    auto* Ready=G.Branch(In,Valid,22,Y);
    auto* Get=G.Call(UPrimitiveComponent::StaticClass(),TEXT("GetMaterial"),22,Y+1,Mesh);
    G.Default(Get,TEXT("ElementIndex"),*FString::FromInt(Slot));
    auto* Bound=G.Branch(Ready->GetThenPin(),G.Valid(Get->GetReturnValuePin(),23,Y+1),24,Y);
    auto* MID=G.Call(UPrimitiveComponent::StaticClass(),TEXT("CreateDynamicMaterialInstance"),25,Y,Mesh);
    G.Default(MID,TEXT("ElementIndex"),*FString::FromInt(Slot));
    auto* Mat=MID->GetReturnValuePin();auto* Ok=G.Branch(G.Run(Bound->GetThenPin(),MID),G.Valid(Mat,26,Y+1),27,Y);
    auto* Seq=G.Sequence(Ok->GetThenPin(),28,Y);int N=0;
    for(const auto& Param:C.Parameters){
        if(N>=2)Seq->AddInputPin();int Row=Y+2*N;
        auto* TargetTexture=C.BackParameters.Contains(Param)?G.Get(C.BackCached,28,Row+1):Tex;
        auto* Read=G.Call(UMaterialInstanceDynamic::StaticClass(),TEXT("K2_GetTextureParameterValue"),29,Row,Mat);
        G.Default(Read,TEXT("ParameterName"),*Param);
        auto* Different=G.Math(TEXT("NotEqual_ObjectObject"),Read->GetReturnValuePin(),30,Row+1,TargetTexture);
        auto* Need=G.Branch(G.Run(Seq->GetThenPinGivenIndex(N++),Read),Different,31,Row);
        auto* Write=G.Call(UMaterialInstanceDynamic::StaticClass(),TEXT("SetTextureParameterValue"),32,Row,Mat);
        G.Default(Write,TEXT("ParameterName"),*Param);G.Link(TargetTexture,Write->FindPinChecked(TEXT("Value")));G.Run(Need->GetThenPin(),Write);
    }
}
}
